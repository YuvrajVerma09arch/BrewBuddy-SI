"""SQLite engine for Daily Brew Part C ("Where is my order?" support desk).

Provides:
- Idempotent schema initialization and CSV auto-seeding (`data/brewbuddy.db`)
- All 6 B-tree indexes for O(log N) lookup at 100k+ scale
- Parameterized order/customer search by phone, order ID, or AWB
- Urgent operational flags (`shipped_over_7d`, `multi_open_tickets`)
- Editable status-based suggested replies and atomic ticket resolution persistence
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import logging
import math
import os
import re
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterator

logger = logging.getLogger("brewbuddy.db")

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = ROOT_DIR / "data" / "brewbuddy.db"
DEFAULT_ORDERS_CSV = ROOT_DIR / "data" / "orders.csv"
DEFAULT_TICKETS_CSV = ROOT_DIR / "data" / "tickets.csv"

VALID_ORDER_STATUSES = ("packed", "shipped", "delivered", "returned")
VALID_TICKET_STATUSES = ("open", "resolved", "all")
VALID_FLAG_FILTERS = ("all", "shipped_over_7d", "multi_open_tickets")

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS orders (
    order_id TEXT PRIMARY KEY COLLATE NOCASE,
    customer_phone TEXT NOT NULL,
    customer_name TEXT NOT NULL,
    created_at TEXT NOT NULL,
    shipped_at TEXT,
    status TEXT NOT NULL CHECK (status IN ('packed', 'shipped', 'delivered', 'returned')),
    courier TEXT NOT NULL DEFAULT '',
    awb TEXT NOT NULL DEFAULT '' COLLATE NOCASE,
    pincode TEXT NOT NULL,
    items TEXT NOT NULL,
    total INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS tickets (
    ticket_id TEXT PRIMARY KEY COLLATE NOCASE,
    customer_phone TEXT NOT NULL,
    created_at TEXT NOT NULL,
    channel TEXT NOT NULL,
    message TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('open', 'resolved')),
    reply_text TEXT DEFAULT NULL,
    replied_at TEXT DEFAULT NULL
);

CREATE INDEX IF NOT EXISTS idx_orders_phone ON orders(customer_phone);
CREATE INDEX IF NOT EXISTS idx_orders_awb ON orders(awb);
CREATE INDEX IF NOT EXISTS idx_orders_created ON orders(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_orders_status_created ON orders(status, created_at);
-- idx_orders_status_shipped is created in init_db AFTER the shipped_at migration
-- below, so pre-existing databases without the column upgrade cleanly.
CREATE INDEX IF NOT EXISTS idx_tickets_phone_status ON tickets(customer_phone, status);
"""

DROP_TABLES_SQL = """
DROP TABLE IF EXISTS tickets;
DROP TABLE IF EXISTS orders;
"""

EXPECTED_INDEXES = (
    "idx_orders_phone",
    "idx_orders_awb",
    "idx_orders_created",
    "idx_orders_status_created",
    "idx_orders_status_shipped",
    "idx_tickets_phone_status",
)


def _resolve_db_path(db_path: Path | str | None = None) -> Path:
    """Resolve the active SQLite database path from arg or BREW_DB_PATH env."""
    if db_path is not None:
        return Path(db_path)
    env_path = os.environ.get("BREW_DB_PATH", "").strip()
    return Path(env_path) if env_path else DEFAULT_DB_PATH


def _parse_iso_utc(value: str) -> datetime:
    """Parse an ISO-8601 timestamp string into a UTC-aware datetime."""
    cleaned = value.strip()
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"
    dt = datetime.fromisoformat(cleaned)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def get_ref_now(ref_now: datetime | None = None) -> datetime:
    """Return reference UTC time (from arg, BREW_REF_NOW env, or current UTC)."""
    if ref_now is not None:
        if ref_now.tzinfo is None:
            return ref_now.replace(tzinfo=timezone.utc)
        return ref_now.astimezone(timezone.utc)

    env_ref = os.environ.get("BREW_REF_NOW", "").strip()
    if env_ref:
        return _parse_iso_utc(env_ref)
    return datetime.now(timezone.utc)


def _iso_utc_z(dt: datetime) -> str:
    """Format a datetime as UTC ISO-8601 string with trailing Z."""
    utc_dt = dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    return utc_dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _order_age_delta(created_at: str, effective_now: datetime) -> timedelta:
    """Return elapsed timedelta since order creation relative to effective_now."""
    return effective_now - _parse_iso_utc(created_at)


def _derive_shipped_at(order_id: str, created_at: str, status: str) -> str | None:
    """Derive a deterministic dispatch timestamp (created_at + 0-2 days) for shipped orders.

    The assignment CSV schema has no shipped_at column, so the DB derives one at
    seed time from the order id (dispatch within the 1-2 business day SLA window).
    Packed orders have not shipped yet, so they get NULL.
    """
    if status == "packed":
        return None
    offset_days = int(hashlib.md5(order_id.encode("utf-8")).hexdigest()[:2], 16) % 3
    return (_parse_iso_utc(created_at) + timedelta(days=offset_days)).strftime("%Y-%m-%dT%H:%M:%S")


def _is_shipped_over_7d(status: str, shipped_at: str, effective_now: datetime) -> bool:
    """Return True if an order has status='shipped' for strictly more than 7 days since dispatch."""
    if status != "shipped":
        return False
    return _order_age_delta(shipped_at, effective_now) > timedelta(days=7)


def _days_since_float(created_at: str, effective_now: datetime) -> float:
    """Return non-negative elapsed days rounded to one decimal place."""
    seconds = max(0.0, _order_age_delta(created_at, effective_now).total_seconds())
    return round(seconds / 86400.0, 1)


def _sql_7d_upper_bound(effective_now: datetime) -> str:
    """Return a conservative SQL ISO upper bound for index-backed >7d scanning."""
    # Add 1s buffer for sub-second precision; exact timedelta check runs in Python.
    bound = (effective_now - timedelta(days=7) + timedelta(seconds=1)).astimezone(timezone.utc)
    return bound.strftime("%Y-%m-%dT%H:%M:%S")


def _validate_limit_offset(limit: int, offset: int) -> tuple[int, int]:
    """Validate pagination bounds at the module boundary."""
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > 200:
        raise ValueError("limit must be an integer between 1 and 200.")
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise ValueError("offset must be a non-negative integer.")
    return limit, offset


def _normalize_phone_candidate(raw_query: str) -> str | None:
    """Extract a 10-digit Indian phone candidate if the query looks like a phone."""
    if not re.fullmatch(r"[\d\s+\-()]+", raw_query):
        return None
    digits = re.sub(r"\D", "", raw_query)
    if len(digits) == 10:
        return digits
    if len(digits) == 12 and digits.startswith("91"):
        return digits[2:]
    if len(digits) == 11 and digits.startswith("0"):
        return digits[1:]
    return None


@contextmanager
def _connect(db_path: Path) -> Iterator[sqlite3.Connection]:
    """Open a configured SQLite connection and close it cleanly."""
    conn = sqlite3.connect(str(db_path), timeout=10.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA busy_timeout = 5000;")
        conn.execute("PRAGMA foreign_keys = ON;")
        yield conn
    finally:
        conn.close()


def _seed_orders_from_csv(conn: sqlite3.Connection, orders_csv: Path) -> int:
    """Bulk-insert orders from CSV inside the active transaction."""
    if not orders_csv.exists():
        raise FileNotFoundError(f"Orders CSV not found: {orders_csv}")

    with orders_csv.open("r", encoding="utf-8", newline="") as f:
        rows = [
            (
                row["order_id"].strip(),
                row["customer_phone"].strip(),
                row["customer_name"].strip(),
                row["created_at"].strip(),
                _derive_shipped_at(
                    row["order_id"].strip(),
                    row["created_at"].strip(),
                    row["status"].strip().lower(),
                ),
                row["status"].strip().lower(),
                row["courier"].strip(),
                row["awb"].strip(),
                row["pincode"].strip(),
                row["items"].strip(),
                int(row["total"]),
            )
            for row in csv.DictReader(f)
        ]

    conn.executemany(
        """
        INSERT INTO orders (
            order_id, customer_phone, customer_name, created_at, shipped_at,
            status, courier, awb, pincode, items, total
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )
    return len(rows)


def _seed_tickets_from_csv(conn: sqlite3.Connection, tickets_csv: Path) -> int:
    """Bulk-insert tickets from CSV inside the active transaction."""
    if not tickets_csv.exists():
        raise FileNotFoundError(f"Tickets CSV not found: {tickets_csv}")

    with tickets_csv.open("r", encoding="utf-8", newline="") as f:
        rows = [
            (
                row["ticket_id"].strip(),
                row["customer_phone"].strip(),
                row["created_at"].strip(),
                row["channel"].strip().lower(),
                row["message"].strip(),
                row["status"].strip().lower(),
                None,
                None,
            )
            for row in csv.DictReader(f)
        ]

    conn.executemany(
        """
        INSERT INTO tickets (
            ticket_id, customer_phone, created_at, channel,
            message, status, reply_text, replied_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )
    return len(rows)


def init_db(
    db_path: Path | str | None = None,
    rebuild: bool = False,
    orders_csv: Path | str | None = None,
    tickets_csv: Path | str | None = None,
) -> dict:
    """Initialize SQLite schema/indexes and seed from CSVs if empty or rebuilding."""
    resolved_db = _resolve_db_path(db_path)
    resolved_orders_csv = Path(orders_csv) if orders_csv is not None else DEFAULT_ORDERS_CSV
    resolved_tickets_csv = Path(tickets_csv) if tickets_csv is not None else DEFAULT_TICKETS_CSV
    resolved_db.parent.mkdir(parents=True, exist_ok=True)

    with _connect(resolved_db) as conn:
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.execute("PRAGMA synchronous = NORMAL;")
        with conn:
            if rebuild:
                conn.executescript(DROP_TABLES_SQL)
            conn.executescript(SCHEMA_SQL)

            orders_count = conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
            tickets_count = conn.execute("SELECT COUNT(*) FROM tickets").fetchone()[0]

            seeded_orders = 0
            seeded_tickets = 0
            if orders_count == 0:
                seeded_orders = _seed_orders_from_csv(conn, resolved_orders_csv)
                orders_count = seeded_orders
            if tickets_count == 0:
                seeded_tickets = _seed_tickets_from_csv(conn, resolved_tickets_csv)
                tickets_count = seeded_tickets

            # Migrate pre-shipped_at databases: add the column and backfill
            # deterministic dispatch timestamps for already-shipped orders.
            order_columns = {row[1] for row in conn.execute("PRAGMA table_info(orders)")}
            if "shipped_at" not in order_columns:
                conn.execute("ALTER TABLE orders ADD COLUMN shipped_at TEXT")
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_orders_status_shipped "
                "ON orders(status, shipped_at)"
            )
            legacy_rows = conn.execute(
                "SELECT order_id, created_at, status FROM orders "
                "WHERE shipped_at IS NULL AND status <> 'packed'"
            ).fetchall()
            for legacy in legacy_rows:
                conn.execute(
                    "UPDATE orders SET shipped_at = ? WHERE order_id = ?",
                    (_derive_shipped_at(legacy["order_id"], legacy["created_at"], legacy["status"]), legacy["order_id"]),
                )

    if seeded_orders or seeded_tickets or rebuild:
        logger.info(
            "db_initialized",
            extra={
                "event": "db_initialized",
                "rebuilt": rebuild,
                "orders_count": orders_count,
                "tickets_count": tickets_count,
            },
        )

    return {
        "db_path": str(resolved_db),
        "rebuilt": rebuild,
        "orders_count": orders_count,
        "tickets_count": tickets_count,
    }


def _ensure_ready(db_path: Path | str | None = None) -> Path:
    """Ensure SQLite DB exists with tables and seeded data before querying."""
    resolved_db = _resolve_db_path(db_path)
    if not resolved_db.exists() or resolved_db.stat().st_size == 0:
        init_db(resolved_db)
        return resolved_db

    with _connect(resolved_db) as conn:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        if not {"orders", "tickets"}.issubset(tables):
            init_db(resolved_db)
            return resolved_db
        orders_cnt = conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
        tickets_cnt = conn.execute("SELECT COUNT(*) FROM tickets").fetchone()[0]
        if orders_cnt == 0 or tickets_cnt == 0:
            init_db(resolved_db)
    return resolved_db


def _enrich_order(row: sqlite3.Row | dict, effective_now: datetime) -> dict:
    """Convert an order row to dict with computed shipped_over_7d and age fields."""
    order = dict(row)
    shipped_ref = order.get("shipped_at") or order["created_at"]
    order["shipped_over_7d"] = _is_shipped_over_7d(
        order["status"], shipped_ref, effective_now
    )
    order["days_since_order"] = _days_since_float(order["created_at"], effective_now)
    order["days_since_shipped"] = _days_since_float(shipped_ref, effective_now)
    return order


def _fetch_open_ticket_counts(conn: sqlite3.Connection) -> dict[str, int]:
    """Return {customer_phone: open_ticket_count} using idx_tickets_phone_status."""
    rows = conn.execute(
        """
        SELECT customer_phone, COUNT(*) AS open_cnt
        FROM tickets
        WHERE status = 'open'
        GROUP BY customer_phone
        """
    ).fetchall()
    return {row["customer_phone"]: int(row["open_cnt"]) for row in rows}


def _fetch_shipped_over_7d_phones(
    conn: sqlite3.Connection, effective_now: datetime
) -> set[str]:
    """Return phones with any shipped order >7d old via idx_orders_status_shipped."""
    upper_bound = _sql_7d_upper_bound(effective_now)
    rows = conn.execute(
        """
        SELECT customer_phone, shipped_at
        FROM orders
        WHERE status = 'shipped' AND shipped_at IS NOT NULL AND shipped_at <= ?
        """,
        (upper_bound,),
    ).fetchall()
    return {
        row["customer_phone"]
        for row in rows
        if _is_shipped_over_7d("shipped", row["shipped_at"], effective_now)
    }


def _compute_single_customer_flags(
    conn: sqlite3.Connection, customer_phone: str, effective_now: datetime
) -> dict:
    """Compute open_ticket_count, shipped_over_7d, and multi_open_tickets for 1 customer."""
    open_cnt = conn.execute(
        """
        SELECT COUNT(*)
        FROM tickets
        WHERE customer_phone = ? AND status = 'open'
        """,
        (customer_phone,),
    ).fetchone()[0]

    upper_bound = _sql_7d_upper_bound(effective_now)
    shipped_rows = conn.execute(
        """
        SELECT shipped_at
        FROM orders
        WHERE customer_phone = ? AND status = 'shipped' AND shipped_at IS NOT NULL AND shipped_at <= ?
        """,
        (customer_phone, upper_bound),
    ).fetchall()
    shipped_over_7d = any(
        _is_shipped_over_7d("shipped", row["shipped_at"], effective_now)
        for row in shipped_rows
    )
    return {
        "open_ticket_count": int(open_cnt),
        "shipped_over_7d": shipped_over_7d,
        "multi_open_tickets": int(open_cnt) > 1,
    }


def _fetch_latest_orders_map(
    conn: sqlite3.Connection, phones: list[str], effective_now: datetime
) -> dict[str, dict]:
    """Batch-fetch latest order per phone in one parameterized query (no N+1)."""
    if not phones:
        return {}
    unique_phones = list(dict.fromkeys(phones))
    placeholders = ",".join("?" for _ in unique_phones)
    query = f"""
        SELECT order_id, customer_phone, customer_name, created_at, shipped_at,
               status, courier, awb, pincode, items, total
        FROM (
            SELECT order_id, customer_phone, customer_name, created_at, shipped_at,
                   status, courier, awb, pincode, items, total,
                   ROW_NUMBER() OVER (
                       PARTITION BY customer_phone
                       ORDER BY created_at DESC, order_id DESC
                   ) AS rn
            FROM orders
            WHERE customer_phone IN ({placeholders})
        )
        WHERE rn = 1
    """
    rows = conn.execute(query, tuple(unique_phones)).fetchall()
    return {
        row["customer_phone"]: _enrich_order(row, effective_now) for row in rows
    }


def build_suggested_reply(
    customer_name: str,
    latest_order: dict | None,
    ref_now: datetime | None = None,
) -> str:
    """Build an editable support reply template based on the customer's latest order."""
    first_name = (customer_name or "").strip() or "there"
    if first_name == "Unknown Customer":
        first_name = "there"

    if latest_order is None:
        return (
            f"Hi {first_name}, thanks for reaching out to Daily Brew! "
            "We could not find an order linked to this phone number yet. "
            "Could you please share your Order ID (e.g. DB10231) or payment reference "
            "so we can look into this right away?"
        )

    order_id = latest_order["order_id"]
    items = latest_order["items"]
    status = latest_order["status"]
    courier = latest_order.get("courier") or "our courier partner"
    awb = latest_order.get("awb") or "pending"
    pincode = latest_order.get("pincode") or ""
    total = latest_order.get("total")
    effective_now = get_ref_now(ref_now)
    age_delta = _order_age_delta(
        latest_order.get("shipped_at") or latest_order["created_at"], effective_now
    )

    if status == "packed":
        return (
            f"Hi {first_name}, thank you for checking in on your Daily Brew order {order_id} "
            f"({items}). Your order is currently packed and ready for pickup — "
            "it will dispatch within 1–2 business days, and we'll share your AWB tracking link "
            "as soon as the courier scans it."
        )

    if status == "shipped":
        if age_delta > timedelta(days=7):
            days_int = max(8, math.ceil(age_delta.total_seconds() / 86400.0))
            return (
                f"Hi {first_name}, we sincerely apologize for the delay on your Daily Brew order "
                f"{order_id} ({items}). It shipped via {courier} (AWB: {awb}) {days_int} days ago "
                "and is overdue beyond our standard 3–7 business day window. "
                f"We have escalated {awb} with {courier}'s priority desk for an urgent update "
                "within 24 hours — if movement doesn't resume, we will dispatch a free replacement "
                "or issue a full refund immediately."
            )
        return (
            f"Hi {first_name}, your Daily Brew order {order_id} ({items}) is currently in transit "
            f"via {courier} (AWB: {awb}) to pin code {pincode}. "
            "Standard delivery takes 3–7 business days from dispatch, and tracking updates "
            "are on the way!"
        )

    if status == "delivered":
        return (
            f"Hi {first_name}, our courier partner {courier} (AWB: {awb}) shows your Daily Brew "
            f"order {order_id} ({items}) as delivered. If you haven't spotted it yet, could you "
            "please check with family members or building security? If anything is missing, "
            "damaged, or warm on arrival, reply with a quick photo within 48 hours and we'll "
            "arrange a free replacement or refund right away."
        )

    if status == "returned":
        return (
            f"Hi {first_name}, we're sorry to see that your Daily Brew order {order_id} ({items}) "
            f"via {courier} (AWB: {awb}) was marked as returned to origin. "
            f"Please let us know whether you'd prefer an immediate free re-dispatch (confirming "
            f"pin code {pincode} & availability) or a full refund of ₹{total} to your original "
            "payment method within 3–5 business days."
        )

    return (
        f"Hi {first_name}, thanks for contacting Daily Brew regarding order {order_id}. "
        "Our support team is reviewing your shipment status and will update you shortly."
    )


def search_orders(
    q: str,
    *,
    db_path: Path | str | None = None,
    ref_now: datetime | None = None,
) -> dict | None:
    """Search by phone, order_id, or AWB and return all customer orders newest-first."""
    query_str = (q or "").strip()
    if len(query_str) < 2 or len(query_str) > 100:
        raise ValueError("Search query must be between 2 and 100 characters.")

    started = time.perf_counter()
    resolved_db = _ensure_ready(db_path)
    effective_now = get_ref_now(ref_now)
    phone_candidate = _normalize_phone_candidate(query_str)

    with _connect(resolved_db) as conn:
        matched_by: str | None = None
        customer_phone: str | None = None

        if phone_candidate is not None:
            row = conn.execute(
                "SELECT customer_phone FROM orders WHERE customer_phone = ? LIMIT 1",
                (phone_candidate,),
            ).fetchone()
            if row is None:
                row = conn.execute(
                    "SELECT customer_phone FROM tickets WHERE customer_phone = ? LIMIT 1",
                    (phone_candidate,),
                ).fetchone()
            if row is not None:
                matched_by = "customer_phone"
                customer_phone = row["customer_phone"]

        if customer_phone is None:
            row = conn.execute(
                "SELECT customer_phone FROM orders WHERE order_id = ? LIMIT 1",
                (query_str,),
            ).fetchone()
            if row is not None:
                matched_by = "order_id"
                customer_phone = row["customer_phone"]

        if customer_phone is None:
            row = conn.execute(
                "SELECT customer_phone FROM orders WHERE awb = ? LIMIT 1",
                (query_str,),
            ).fetchone()
            if row is not None:
                matched_by = "awb"
                customer_phone = row["customer_phone"]

        if customer_phone is None or matched_by is None:
            return None

        order_rows = conn.execute(
            """
            SELECT order_id, customer_phone, customer_name, created_at, shipped_at,
                   status, courier, awb, pincode, items, total
            FROM orders
            WHERE customer_phone = ?
            ORDER BY created_at DESC, order_id DESC
            """,
            (customer_phone,),
        ).fetchall()

        ticket_rows = conn.execute(
            """
            SELECT ticket_id, customer_phone, created_at, channel,
                   message, status, reply_text, replied_at
            FROM tickets
            WHERE customer_phone = ?
            ORDER BY created_at DESC, ticket_id DESC
            """,
            (customer_phone,),
        ).fetchall()

        orders = [_enrich_order(row, effective_now) for row in order_rows]
        tickets = [dict(row) for row in ticket_rows]
        open_ticket_count = sum(1 for t in tickets if t["status"] == "open")
        shipped_over_7d = any(o["shipped_over_7d"] for o in orders)
        customer_name = orders[0]["customer_name"] if orders else "Unknown Customer"

    latency_ms = round((time.perf_counter() - started) * 1000, 2)
    logger.info(
        "orders_searched",
        extra={
            "event": "orders_searched",
            "matched_by": matched_by,
            "orders_found": len(orders),
            "latency_ms": latency_ms,
        },
    )

    return {
        "query": query_str,
        "matched_by": matched_by,
        "customer": {
            "customer_name": customer_name,
            "customer_phone": customer_phone,
            "total_orders": len(orders),
            "open_ticket_count": open_ticket_count,
            "flags": {
                "shipped_over_7d": shipped_over_7d,
                "multi_open_tickets": open_ticket_count > 1,
            },
        },
        "orders": orders,
        "tickets": tickets,
    }


def list_tickets(
    status: str = "open",
    flag: str = "all",
    limit: int = 50,
    offset: int = 0,
    *,
    db_path: Path | str | None = None,
    ref_now: datetime | None = None,
) -> dict:
    """List paginated support tickets enriched with latest order, flags, and reply template."""
    norm_status = (status or "open").strip().lower()
    norm_flag = (flag or "all").strip().lower()
    if norm_status not in VALID_TICKET_STATUSES:
        raise ValueError(f"Invalid status '{status}'. Must be one of {VALID_TICKET_STATUSES}.")
    if norm_flag not in VALID_FLAG_FILTERS:
        raise ValueError(f"Invalid flag '{flag}'. Must be one of {VALID_FLAG_FILTERS}.")
    limit, offset = _validate_limit_offset(limit, offset)

    resolved_db = _ensure_ready(db_path)
    effective_now = get_ref_now(ref_now)

    with _connect(resolved_db) as conn:
        open_counts_by_phone = _fetch_open_ticket_counts(conn)
        shipped_over_7d_phones = _fetch_shipped_over_7d_phones(conn, effective_now)

        if norm_status == "all":
            all_matching_status = conn.execute(
                """
                SELECT ticket_id, customer_phone, created_at, channel,
                       message, status, reply_text, replied_at
                FROM tickets
                ORDER BY status ASC, created_at DESC, ticket_id DESC
                """
            ).fetchall()
        else:
            all_matching_status = conn.execute(
                """
                SELECT ticket_id, customer_phone, created_at, channel,
                       message, status, reply_text, replied_at
                FROM tickets
                WHERE status = ?
                ORDER BY created_at DESC, ticket_id DESC
                """,
                (norm_status,),
            ).fetchall()

        total_tickets = conn.execute("SELECT COUNT(*) FROM tickets").fetchone()[0]
        total_open = sum(open_counts_by_phone.values())
        total_resolved = int(total_tickets) - total_open

        status_shipped_over_7d_cnt = 0
        status_multi_open_cnt = 0
        filtered_rows: list[dict] = []

        for row in all_matching_status:
            phone = row["customer_phone"]
            open_cnt = open_counts_by_phone.get(phone, 0)
            has_shipped_7d = phone in shipped_over_7d_phones
            has_multi_open = open_cnt > 1

            if has_shipped_7d:
                status_shipped_over_7d_cnt += 1
            if has_multi_open:
                status_multi_open_cnt += 1

            if norm_flag == "shipped_over_7d" and not has_shipped_7d:
                continue
            if norm_flag == "multi_open_tickets" and not has_multi_open:
                continue

            item = dict(row)
            item["_open_cnt"] = open_cnt
            item["_flags"] = {
                "shipped_over_7d": has_shipped_7d,
                "multi_open_tickets": has_multi_open,
            }
            filtered_rows.append(item)

        total_filtered = len(filtered_rows)
        page_rows = filtered_rows[offset : offset + limit]
        latest_orders = _fetch_latest_orders_map(
            conn, [r["customer_phone"] for r in page_rows], effective_now
        )

    items: list[dict] = []
    for row in page_rows:
        phone = row["customer_phone"]
        latest_order = latest_orders.get(phone)
        customer_name = (
            latest_order["customer_name"] if latest_order is not None else "Unknown Customer"
        )
        items.append(
            {
                "ticket_id": row["ticket_id"],
                "customer_phone": phone,
                "customer_name": customer_name,
                "created_at": row["created_at"],
                "channel": row["channel"],
                "message": row["message"],
                "status": row["status"],
                "reply_text": row["reply_text"],
                "replied_at": row["replied_at"],
                "latest_order": latest_order,
                "suggested_reply": build_suggested_reply(
                    customer_name, latest_order, effective_now
                ),
                "open_ticket_count": row["_open_cnt"],
                "flags": row["_flags"],
            }
        )

    return {
        "items": items,
        "pagination": {
            "limit": limit,
            "offset": offset,
            "total": total_filtered,
            "has_more": (offset + len(items)) < total_filtered,
        },
        "counts": {
            "total": int(total_tickets),
            "open": int(total_open),
            "resolved": int(total_resolved),
            "shipped_over_7d": status_shipped_over_7d_cnt,
            "multi_open_tickets": status_multi_open_cnt,
            "filtered": total_filtered,
        },
    }


def get_flags(
    limit: int = 50,
    offset: int = 0,
    *,
    db_path: Path | str | None = None,
    ref_now: datetime | None = None,
) -> dict:
    """Return operational flags summary plus paginated overdue orders and multi-ticket customers."""
    limit, offset = _validate_limit_offset(limit, offset)
    resolved_db = _ensure_ready(db_path)
    effective_now = get_ref_now(ref_now)
    upper_bound = _sql_7d_upper_bound(effective_now)

    with _connect(resolved_db) as conn:
        open_counts_by_phone = _fetch_open_ticket_counts(conn)
        open_tickets_count = sum(open_counts_by_phone.values())

        candidate_orders = conn.execute(
            """
            SELECT order_id, customer_phone, customer_name, created_at, shipped_at,
                   status, courier, awb, pincode, items, total
            FROM orders
            WHERE status = 'shipped' AND shipped_at IS NOT NULL AND shipped_at <= ?
            ORDER BY shipped_at ASC, order_id ASC
            """,
            (upper_bound,),
        ).fetchall()

        overdue_orders_all = [
            _enrich_order(row, effective_now)
            for row in candidate_orders
            if _is_shipped_over_7d("shipped", row["shipped_at"], effective_now)
        ]
        shipped_over_7d_count = len(overdue_orders_all)
        shipped_over_7d_page = overdue_orders_all[offset : offset + limit]
        for order in shipped_over_7d_page:
            order["open_ticket_count"] = open_counts_by_phone.get(
                order["customer_phone"], 0
            )

        multi_rows = conn.execute(
            """
            SELECT customer_phone,
                   COUNT(*) AS open_ticket_count,
                   MAX(created_at) AS latest_ticket_at
            FROM tickets
            WHERE status = 'open'
            GROUP BY customer_phone
            HAVING COUNT(*) > 1
            ORDER BY open_ticket_count DESC, latest_ticket_at DESC, customer_phone ASC
            """
        ).fetchall()

        multi_customers_count = len(multi_rows)
        multi_page_rows = multi_rows[offset : offset + limit]
        multi_phones = [row["customer_phone"] for row in multi_page_rows]
        latest_orders = _fetch_latest_orders_map(conn, multi_phones, effective_now)

        ticket_ids_by_phone: dict[str, list[str]] = {}
        if multi_phones:
            placeholders = ",".join("?" for _ in multi_phones)
            open_ticket_rows = conn.execute(
                f"""
                SELECT ticket_id, customer_phone
                FROM tickets
                WHERE status = 'open' AND customer_phone IN ({placeholders})
                ORDER BY created_at DESC, ticket_id DESC
                """,
                tuple(multi_phones),
            ).fetchall()
            for tr in open_ticket_rows:
                ticket_ids_by_phone.setdefault(tr["customer_phone"], []).append(
                    tr["ticket_id"]
                )

        multi_open_ticket_customers = []
        for row in multi_page_rows:
            phone = row["customer_phone"]
            latest_order = latest_orders.get(phone)
            multi_open_ticket_customers.append(
                {
                    "customer_phone": phone,
                    "customer_name": (
                        latest_order["customer_name"]
                        if latest_order is not None
                        else "Unknown Customer"
                    ),
                    "open_ticket_count": int(row["open_ticket_count"]),
                    "ticket_ids": ticket_ids_by_phone.get(phone, []),
                    "latest_ticket_at": row["latest_ticket_at"],
                    "latest_order_id": latest_order["order_id"] if latest_order else None,
                    "latest_order_status": latest_order["status"] if latest_order else None,
                }
            )

    return {
        "ref_now": _iso_utc_z(effective_now),
        "summary": {
            "shipped_over_7d_count": shipped_over_7d_count,
            "multi_open_ticket_customers_count": multi_customers_count,
            "open_tickets_count": int(open_tickets_count),
        },
        "shipped_over_7d_orders": shipped_over_7d_page,
        "multi_open_ticket_customers": multi_open_ticket_customers,
        "pagination": {
            "limit": limit,
            "offset": offset,
        },
    }


def resolve_ticket(
    ticket_id: str,
    reply_text: str,
    *,
    db_path: Path | str | None = None,
    ref_now: datetime | None = None,
) -> dict | None:
    """Persist reply_text, mark ticket status='resolved', and return refreshed flags."""
    norm_ticket_id = (ticket_id or "").strip()
    if not norm_ticket_id:
        raise ValueError("ticket_id is required.")

    cleaned_reply = (reply_text or "").strip()
    if len(cleaned_reply) < 1 or len(cleaned_reply) > 2000:
        raise ValueError("reply_text must be between 1 and 2000 characters.")

    resolved_db = _ensure_ready(db_path)
    effective_now = get_ref_now(ref_now)
    replied_at = _iso_utc_z(datetime.now(timezone.utc))

    with _connect(resolved_db) as conn:
        with conn:
            existing = conn.execute(
                "SELECT ticket_id, customer_phone FROM tickets WHERE ticket_id = ?",
                (norm_ticket_id,),
            ).fetchone()
            if existing is None:
                return None

            canonical_id = existing["ticket_id"]
            customer_phone = existing["customer_phone"]

            conn.execute(
                """
                UPDATE tickets
                SET status = 'resolved', reply_text = ?, replied_at = ?
                WHERE ticket_id = ?
                """,
                (cleaned_reply, replied_at, canonical_id),
            )

            updated_row = conn.execute(
                """
                SELECT ticket_id, customer_phone, created_at, channel,
                       message, status, reply_text, replied_at
                FROM tickets
                WHERE ticket_id = ?
                """,
                (canonical_id,),
            ).fetchone()

            latest_map = _fetch_latest_orders_map(conn, [customer_phone], effective_now)
            latest_order = latest_map.get(customer_phone)
            customer_flags = _compute_single_customer_flags(
                conn, customer_phone, effective_now
            )

    updated_ticket = dict(updated_row)
    updated_ticket["customer_name"] = (
        latest_order["customer_name"] if latest_order is not None else "Unknown Customer"
    )

    logger.info(
        "ticket_resolved",
        extra={
            "event": "ticket_resolved",
            "ticket_id": canonical_id,
            "open_ticket_count": customer_flags["open_ticket_count"],
        },
    )

    return {
        "ticket": updated_ticket,
        "customer_flags": customer_flags,
    }


def get_db_stats(*, db_path: Path | str | None = None) -> dict:
    """Return database readiness and table counts for health checks."""
    resolved_db = _ensure_ready(db_path)
    with _connect(resolved_db) as conn:
        orders_count = conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
        tickets_count = conn.execute("SELECT COUNT(*) FROM tickets").fetchone()[0]
        open_tickets_count = conn.execute(
            "SELECT COUNT(*) FROM tickets WHERE status = 'open'"
        ).fetchone()[0]
        indexes = [
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            ).fetchall()
        ]
    return {
        "db_ready": True,
        "orders_count": int(orders_count),
        "tickets_count": int(tickets_count),
        "open_tickets_count": int(open_tickets_count),
        "indexes": indexes,
    }


def main() -> None:
    """CLI entrypoint for `python -m src.db [--rebuild]`."""
    parser = argparse.ArgumentParser(
        description="Initialize or rebuild Daily Brew SQLite database."
    )
    parser.add_argument(
        "--rebuild",
        action="store_true",
        help="Drop existing tables and re-seed from CSV files.",
    )
    args = parser.parse_args()

    init_result = init_db(rebuild=args.rebuild)
    stats = get_db_stats()
    flags = get_flags()
    print(
        f"SQLite DB ready at {init_result['db_path']} (rebuilt={init_result['rebuilt']}): "
        f"orders={stats['orders_count']}, tickets={stats['tickets_count']}, "
        f"open_tickets={stats['open_tickets_count']}"
    )
    print(f"Indexes ({len(stats['indexes'])}): {', '.join(stats['indexes'])}")
    print(
        f"Flags (ref_now={flags['ref_now']}): "
        f"shipped_over_7d={flags['summary']['shipped_over_7d_count']}, "
        f"multi_open_ticket_customers={flags['summary']['multi_open_ticket_customers_count']}"
    )


if __name__ == "__main__":
    main()

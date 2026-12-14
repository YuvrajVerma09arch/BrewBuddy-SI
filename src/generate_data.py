"""Deterministic dataset generator for Daily Brew Part C (`orders.csv` & `tickets.csv`).

Generates:
- `data/orders.csv`: 1,000 rows (`DB10231`..`DB11230`), preserving PDF sample rows
  `DB10231`..`DB10234` verbatim at the top.
- `data/tickets.csv`: 50 rows (`T501`..`T550`), preserving PDF sample rows
  `T501`..`T502` verbatim at the top and ensuring realistic test cases for
  `shipped_over_7d`, `multi_open_tickets`, `resolved` history, and `no_order`.
"""

from __future__ import annotations

import csv
import random
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"
ORDERS_CSV_PATH = DATA_DIR / "orders.csv"
TICKETS_CSV_PATH = DATA_DIR / "tickets.csv"

SEED = 42
REF_NOW = datetime(2026, 12, 14, 15, 0, 0)
DATE_START = datetime(2026, 11, 1, 8, 0, 0)

ORDERS_HEADER = (
    "order_id,customer_phone,customer_name,created_at,status,courier,awb,pincode,items,total"
)
TICKETS_HEADER = "ticket_id,customer_phone,created_at,channel,message,status"

# Exact PDF sample rows (must remain verbatim byte-for-byte).
VERBATIM_ORDER_LINES = [
    'DB10231,9876500011,Asha R,2026-11-20T10:12:00,shipped,Delhivery,DL883201,560034,"Cold Brew 6-pack x1",540',
    'DB10232,9876500022,Rohit K,2026-11-21T14:40:00,delivered,BlueDart,BD772110,400050,"Beans 250g x2",798',
    'DB10233,9876500011,Asha R,2026-11-25T09:05:00,packed,,,560034,"Instant Coffee x3",747',
    'DB10234,9876500033,Meera S,2026-11-18T18:22:00,returned,Delhivery,DL883355,110017,"Cold Brew 6-pack x1",540',
]

VERBATIM_TICKET_LINES = [
    'T501,9876500011,2026-11-26T11:00:00,whatsapp,"where is my order??",open',
    'T502,9876500033,2026-11-26T12:30:00,email,"I never got my coffee, refund please",open',
]

RESERVED_PHONES = {"9876500011", "9876500022", "9876500033", "9876599999"}
RESERVED_AWBS = {"DL883201", "BD772110", "DL883355"}

FIRST_NAMES = [
    "Aarav", "Aditi", "Aditya", "Akash", "Ananya", "Anirudh", "Anjali", "Arjun",
    "Aryan", "Ayush", "Bhavana", "Chaitanya", "Deepak", "Devika", "Divya", "Esha",
    "Gaurav", "Harsh", "Harshita", "Ishaan", "Ishita", "Jhanvi", "Kabir", "Karthik",
    "Kavya", "Kriti", "Kunal", "Lakshmi", "Madhav", "Manish", "Mayank", "Mihir",
    "Nandini", "Neha", "Nikhil", "Nisha", "Pallavi", "Pooja", "Pranav", "Priya",
    "Rahul", "Rajesh", "Rhea", "Rishabh", "Ritika", "Rohan", "Sagar", "Sahil",
    "Sakshi", "Sameer", "Sanya", "Shreya", "Siddharth", "Simran", "Sneha", "Sonal",
    "Swati", "Tanvi", "Tarun", "Uday", "Vaishnavi", "Varun", "Vedant", "Vikram",
    "Vivek", "Yash", "Zoya",
]
LAST_INITIALS = list("ABCDEFGHJKLMNPRSTV")

INDIAN_PINCODES = [
    "560001", "560034", "560038", "560076", "560102",  # Bengaluru
    "400001", "400050", "400053", "400072", "400092",  # Mumbai
    "110001", "110016", "110017", "110024", "110075",  # Delhi
    "500001", "500032", "500081", "500084",            # Hyderabad
    "600001", "600017", "600041", "600097",            # Chennai
    "411001", "411004", "411014", "411045",            # Pune
    "700001", "700019", "700064",                      # Kolkata
    "122001", "122009", "201301",                      # NCR
    "380009", "380015", "302001", "682016",            # Ahmedabad / Jaipur / Kochi
]

CATALOG = [
    ("Cold Brew 6-pack", 540, 38),
    ("Hazelnut Cold Brew 6-pack", 580, 22),
    ("Beans 250g", 399, 22),
    ("Instant Coffee", 249, 18),
]

COURIERS = [
    ("Delhivery", "DL", 45),
    ("BlueDart", "BD", 30),
    ("Xpressbees", "XB", 15),
    ("Shadowfax", "SF", 10),
]

CHANNELS = ["whatsapp", "email", "instagram", "web"]


@dataclass(frozen=True)
class CustomerProfile:
    """Deterministic customer identity for repeatable multi-order generation."""

    phone: str
    name: str
    pincode: str


def _csv_quote(value: str) -> str:
    """Wrap text values in double quotes matching the PDF sample CSV formatting."""
    escaped = value.replace('"', '""')
    return f'"{escaped}"'


def _random_timestamp(rng: random.Random, start: datetime, end: datetime) -> str:
    """Return an ISO-8601 timestamp string between start and end (inclusive)."""
    total_seconds = int((end - start).total_seconds())
    offset = rng.randint(0, max(total_seconds, 0))
    dt = start + timedelta(seconds=offset)
    return dt.strftime("%Y-%m-%dT%H:%M:%S")


def _generate_customers(rng: random.Random, count: int) -> list[CustomerProfile]:
    """Create unique customer profiles with 10-digit Indian phone numbers."""
    phones_seen = set(RESERVED_PHONES)
    customers: list[CustomerProfile] = []
    prefixes = ("98", "97", "99", "96", "91", "88", "87", "70", "63")

    while len(customers) < count:
        prefix = rng.choice(prefixes)
        phone = prefix + f"{rng.randint(10000000, 99999999)}"
        if phone in phones_seen:
            continue
        phones_seen.add(phone)
        name = f"{rng.choice(FIRST_NAMES)} {rng.choice(LAST_INITIALS)}"
        pincode = rng.choice(INDIAN_PINCODES)
        customers.append(CustomerProfile(phone=phone, name=name, pincode=pincode))

    return customers


def _pick_items_and_total(rng: random.Random) -> tuple[str, int]:
    """Generate realistic Daily Brew order line items and exact INR total."""
    names = [item[0] for item in CATALOG]
    prices = {item[0]: item[1] for item in CATALOG}
    weights = [item[2] for item in CATALOG]

    primary = rng.choices(names, weights=weights, k=1)[0]
    qty1 = rng.choices([1, 2, 3], weights=[62, 28, 10], k=1)[0]
    total = prices[primary] * qty1
    parts = [f"{primary} x{qty1}"]

    # ~22% of orders contain a second product SKU
    if rng.random() < 0.22:
        secondary = rng.choice([n for n in names if n != primary])
        qty2 = rng.choices([1, 2], weights=[78, 22], k=1)[0]
        total += prices[secondary] * qty2
        parts.append(f"{secondary} x{qty2}")

    return ", ".join(parts), total


def _pick_courier_and_awb(
    rng: random.Random, status: str, seen_awbs: set[str]
) -> tuple[str, str]:
    """Return empty courier/awb for packed orders, unique tracking otherwise."""
    if status == "packed":
        return "", ""

    names = [c[0] for c in COURIERS]
    prefixes = {c[0]: c[1] for c in COURIERS}
    weights = [c[2] for c in COURIERS]
    courier = rng.choices(names, weights=weights, k=1)[0]
    prefix = prefixes[courier]

    while True:
        awb = f"{prefix}{rng.randint(100000, 999999)}"
        if awb not in seen_awbs:
            seen_awbs.add(awb)
            return courier, awb


def _pick_status_and_timestamp(rng: random.Random) -> tuple[str, str]:
    """Choose realistic order status and timestamp across 2026-11-01..2026-12-14."""
    bucket = rng.random()
    if bucket < 0.58:
        status = "delivered"
        ts = _random_timestamp(rng, DATE_START, datetime(2026, 12, 13, 21, 0, 0))
    elif bucket < 0.72:
        status = "shipped"
        # Recent shipment (<= 7 days relative to 2026-12-14)
        ts = _random_timestamp(
            rng, datetime(2026, 12, 8, 8, 0, 0), datetime(2026, 12, 14, 14, 30, 0)
        )
    elif bucket < 0.785:
        status = "shipped"
        # Delayed shipment (> 7 days relative to 2026-12-14 -> triggers shipped_over_7d)
        ts = _random_timestamp(
            rng, datetime(2026, 11, 15, 8, 0, 0), datetime(2026, 12, 5, 22, 0, 0)
        )
    elif bucket < 0.93:
        status = "packed"
        ts = _random_timestamp(
            rng, datetime(2026, 12, 9, 8, 0, 0), datetime(2026, 12, 14, 14, 45, 0)
        )
    else:
        status = "returned"
        ts = _random_timestamp(
            rng, datetime(2026, 11, 3, 9, 0, 0), datetime(2026, 12, 10, 20, 0, 0)
        )
    return status, ts


def _generate_orders(rng: random.Random, customers: list[CustomerProfile]) -> list[dict]:
    """Generate 996 synthetic orders (DB10235..DB11230) following sample rows."""
    seen_awbs = set(RESERVED_AWBS)
    orders: list[dict] = []

    # Ensure every customer gets at least one order first (~420 orders),
    # then assign remaining orders across the pool to create repeat buyers.
    assigned_customers: list[CustomerProfile] = list(customers)
    while len(assigned_customers) < 996:
        assigned_customers.append(rng.choice(customers))
    rng.shuffle(assigned_customers)

    for idx, cust in enumerate(assigned_customers, start=10235):
        order_id = f"DB{idx}"
        status, created_at = _pick_status_and_timestamp(rng)
        courier, awb = _pick_courier_and_awb(rng, status, seen_awbs)
        items, total = _pick_items_and_total(rng)
        orders.append(
            {
                "order_id": order_id,
                "customer_phone": cust.phone,
                "customer_name": cust.name,
                "created_at": created_at,
                "status": status,
                "courier": courier,
                "awb": awb,
                "pincode": cust.pincode,
                "items": items,
                "total": total,
            }
        )

    return orders


def _latest_orders_by_phone(orders: list[dict]) -> dict[str, dict]:
    """Return each customer's newest order dict from generated order rows."""
    latest: dict[str, dict] = {}
    for row in orders:
        phone = row["customer_phone"]
        prev = latest.get(phone)
        if prev is None or (row["created_at"], row["order_id"]) > (
            prev["created_at"],
            prev["order_id"],
        ):
            latest[phone] = row
    return latest


def _is_shipped_over_7d(order: dict, ref_now: datetime = REF_NOW) -> bool:
    """Return True if an order is shipped and older than 7 days relative to ref_now."""
    if order["status"] != "shipped":
        return False
    created = datetime.fromisoformat(order["created_at"])
    return (ref_now - created) > timedelta(days=7)


def _message_for_order(rng: random.Random, order: dict, attempt: int = 1) -> str:
    """Pick a realistic support ticket message aligned with the customer's latest order."""
    oid = order["order_id"]
    status = order["status"]
    if _is_shipped_over_7d(order):
        templates = [
            f"Order {oid} shipped more than a week ago and tracking hasn't moved. Where is it?",
            f"Hi team, still waiting for {oid}. AWB {order['awb']} is stuck in transit since last week!",
            f"Mera order {oid} abhi tak nahi aaya, please check urgently.",
        ]
    elif status == "packed":
        templates = [
            f"My order {oid} has been in packed status, when will it ship?",
            f"Order {oid} packed dikha raha hai — dispatch kab hoga?",
            f"Can you share tracking link for {oid}? Need it before weekend.",
        ]
    elif status == "shipped":
        templates = [
            f"Where is my order {oid}? Tracking shows in transit.",
            f"Could you share expected delivery date for {oid} ({order['courier']})?",
            f"Please check delivery update for order {oid}.",
        ]
    elif status == "delivered":
        templates = [
            f"App shows {oid} delivered today, but I have not received the box yet.",
            f"Order {oid} arrived with one bottle slightly leaking, please help.",
            f"Received {oid}, need GST invoice copy on email please.",
        ]
    else:  # returned
        templates = [
            f"Why was my order {oid} returned without any delivery call?",
            f"Tracking says {oid} is returning to origin — please re-ship or refund.",
            f"Courier returned {oid}, when will I get my refund?",
        ]

    if attempt > 1:
        followups = [
            f"Following up again on {oid} — no update received since yesterday!",
            f"Second message regarding {oid}: please respond urgently.",
            f"Still waiting for a reply on order {oid}, kindly escalate.",
        ]
        return followups[(attempt - 2) % len(followups)]
    return rng.choice(templates)


def _generate_tickets(rng: random.Random, orders: list[dict]) -> list[dict]:
    """Generate 48 synthetic tickets (T503..T550) covering all flags and edge cases."""
    latest_by_phone = _latest_orders_by_phone(orders)
    cutoff_7d = REF_NOW - timedelta(days=7)

    delayed_phones = [
        p for p, o in latest_by_phone.items() if _is_shipped_over_7d(o)
    ]
    packed_phones = [
        p for p, o in latest_by_phone.items() if o["status"] == "packed"
    ]
    shipped_recent_phones = [
        p
        for p, o in latest_by_phone.items()
        if o["status"] == "shipped" and not _is_shipped_over_7d(o)
    ]
    delivered_phones = [
        p for p, o in latest_by_phone.items() if o["status"] == "delivered"
    ]
    returned_phones = [
        p for p, o in latest_by_phone.items() if o["status"] == "returned"
    ]

    tickets: list[dict] = []
    used_phones: set[str] = set()

    def take_phones(pool: list[str], count: int) -> list[str]:
        candidates = [p for p in pool if p not in used_phones]
        rng.shuffle(candidates)
        picked = candidates[:count]
        used_phones.update(picked)
        return picked

    def add_ticket(phone: str, created_at: str, channel: str, message: str, status: str) -> None:
        tickets.append(
            {
                "customer_phone": phone,
                "created_at": created_at,
                "channel": channel,
                "message": message,
                "status": status,
            }
        )

    # 1. Multi-open-ticket customers (8 distinct customers >= 6 requirement)
    #    Mix: 3 shipped_over_7d + 2 packed + 1 shipped_recent + 1 delivered + 1 returned
    multi_groups = [
        (take_phones(delayed_phones, 3), 3),         # 3 customers x 2-3 open tickets
        (take_phones(packed_phones, 2), 2),          # 2 customers x 2 open tickets
        (take_phones(shipped_recent_phones, 1), 2),  # 1 customer x 2 open tickets
        (take_phones(delivered_phones, 1), 2),       # 1 customer x 2 open tickets
        (take_phones(returned_phones, 1), 2),        # 1 customer x 2 open tickets
    ]

    multi_total_count = 0
    for idx_group, (phones, _) in enumerate(multi_groups):
        for idx_p, phone in enumerate(phones):
            order = latest_by_phone[phone]
            order_dt = datetime.fromisoformat(order["created_at"])
            start_dt = max(order_dt + timedelta(hours=3), datetime(2026, 11, 27, 9, 0, 0))
            if start_dt >= REF_NOW - timedelta(hours=2):
                start_dt = REF_NOW - timedelta(hours=6)

            num_open = 3 if (idx_group == 0 and idx_p == 0) else 2
            multi_total_count += num_open
            prev_dt = start_dt - timedelta(minutes=1)
            for attempt in range(1, num_open + 1):
                remaining_slots = num_open - attempt
                window_end = REF_NOW - timedelta(minutes=10 + remaining_slots * 45)
                t_start = min(prev_dt + timedelta(minutes=15), window_end)
                ts = _random_timestamp(rng, t_start, window_end)
                prev_dt = datetime.fromisoformat(ts)
                add_ticket(
                    phone=phone,
                    created_at=ts,
                    channel=rng.choice(CHANNELS),
                    message=_message_for_order(rng, order, attempt=attempt),
                    status="open",
                )

    # 2. Single open tickets across every order status (including more shipped_over_7d)
    single_open_specs = [
        (take_phones(delayed_phones, 7), "open"),
        (take_phones(packed_phones, 4), "open"),
        (take_phones(shipped_recent_phones, 4), "open"),
        (take_phones(delivered_phones, 3), "open"),
        (take_phones(returned_phones, 2), "open"),
    ]
    for phones, status in single_open_specs:
        for phone in phones:
            order = latest_by_phone[phone]
            order_dt = datetime.fromisoformat(order["created_at"])
            start_dt = max(order_dt + timedelta(hours=4), datetime(2026, 11, 28, 9, 0, 0))
            if start_dt >= REF_NOW:
                start_dt = REF_NOW - timedelta(hours=3)
            ts = _random_timestamp(rng, start_dt, REF_NOW - timedelta(minutes=5))
            add_ticket(
                phone=phone,
                created_at=ts,
                channel=rng.choice(CHANNELS),
                message=_message_for_order(rng, order, attempt=1),
                status=status,
            )

    # 3. 1 open ticket for a customer with 0 orders (tests no_order fallback template)
    add_ticket(
        phone="9876599999",
        created_at="2026-12-14T11:20:00",
        channel="whatsapp",
        message="UPI payment got debited 20 mins ago for Cold Brew, but I cannot see my Order ID.",
        status="open",
    )

    # 4. Fill remaining slots up to 48 generated tickets (T503..T550) with resolved history
    remaining = 48 - len(tickets)
    resolved_pool = take_phones(delivered_phones + shipped_recent_phones + returned_phones, remaining)
    for phone in resolved_pool:
        order = latest_by_phone[phone]
        order_dt = datetime.fromisoformat(order["created_at"])
        start_dt = min(order_dt + timedelta(hours=4), cutoff_7d)
        end_dt = min(start_dt + timedelta(days=3), REF_NOW - timedelta(hours=12))
        if end_dt <= start_dt:
            start_dt = datetime(2026, 11, 10, 9, 0, 0)
            end_dt = datetime(2026, 12, 10, 18, 0, 0)
        ts = _random_timestamp(rng, start_dt, end_dt)
        add_ticket(
            phone=phone,
            created_at=ts,
            channel=rng.choice(CHANNELS),
            message=_message_for_order(rng, order, attempt=1),
            status="resolved",
        )

    # Sort generated tickets roughly chronologically before assigning T503..T550
    tickets.sort(key=lambda row: (row["created_at"], row["customer_phone"]))
    for idx, row in enumerate(tickets, start=503):
        row["ticket_id"] = f"T{idx}"

    return tickets


def generate_all(
    orders_path: Path = ORDERS_CSV_PATH,
    tickets_path: Path = TICKETS_CSV_PATH,
    seed: int = SEED,
) -> dict[str, int]:
    """Generate deterministic `orders.csv` and `tickets.csv` and return summary counts."""
    rng = random.Random(seed)
    orders_path.parent.mkdir(parents=True, exist_ok=True)
    tickets_path.parent.mkdir(parents=True, exist_ok=True)

    customers = _generate_customers(rng, count=420)
    generated_orders = _generate_orders(rng, customers)
    generated_tickets = _generate_tickets(rng, generated_orders)

    with orders_path.open("w", encoding="utf-8", newline="\n") as f:
        f.write(ORDERS_HEADER + "\n")
        for line in VERBATIM_ORDER_LINES:
            f.write(line + "\n")
        for row in generated_orders:
            fields = [
                row["order_id"],
                row["customer_phone"],
                row["customer_name"],
                row["created_at"],
                row["status"],
                row["courier"],
                row["awb"],
                row["pincode"],
                _csv_quote(row["items"]),
                str(row["total"]),
            ]
            f.write(",".join(fields) + "\n")

    with tickets_path.open("w", encoding="utf-8", newline="\n") as f:
        f.write(TICKETS_HEADER + "\n")
        for line in VERBATIM_TICKET_LINES:
            f.write(line + "\n")
        for row in generated_tickets:
            fields = [
                row["ticket_id"],
                row["customer_phone"],
                row["created_at"],
                row["channel"],
                _csv_quote(row["message"]),
                row["status"],
            ]
            f.write(",".join(fields) + "\n")

    # Parse back from disk using csv.DictReader to verify CSV integrity & preview flags
    with orders_path.open("r", encoding="utf-8", newline="") as f:
        all_orders = list(csv.DictReader(f))
    with tickets_path.open("r", encoding="utf-8", newline="") as f:
        all_tickets = list(csv.DictReader(f))

    shipped_over_7d = sum(1 for o in all_orders if _is_shipped_over_7d(o, REF_NOW))
    open_by_phone: dict[str, int] = {}
    for t in all_tickets:
        if t["status"] == "open":
            open_by_phone[t["customer_phone"]] = open_by_phone.get(t["customer_phone"], 0) + 1
    multi_open_customers = sum(1 for cnt in open_by_phone.values() if cnt > 1)

    return {
        "orders_count": len(all_orders),
        "tickets_count": len(all_tickets),
        "open_tickets_count": sum(open_by_phone.values()),
        "shipped_over_7d_orders": shipped_over_7d,
        "multi_open_ticket_customers": multi_open_customers,
    }


def main() -> None:
    """CLI entrypoint for `python -m src.generate_data`."""
    stats = generate_all()
    print(
        f"Generated {ORDERS_CSV_PATH.relative_to(ROOT_DIR)} ({stats['orders_count']} orders) "
        f"and {TICKETS_CSV_PATH.relative_to(ROOT_DIR)} ({stats['tickets_count']} tickets)."
    )
    print(
        f"Preview relative to {REF_NOW.isoformat()}: "
        f"open_tickets={stats['open_tickets_count']}, "
        f"shipped_over_7d_orders={stats['shipped_over_7d_orders']}, "
        f"multi_open_ticket_customers={stats['multi_open_ticket_customers']}"
    )


if __name__ == "__main__":
    main()

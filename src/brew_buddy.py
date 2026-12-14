"""Optimized Brew Buddy AI engine (Cache -> Skip-LLM -> BM25/Hinglish Top-3 -> Model Router)."""

from __future__ import annotations

import json
import re
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.config_loader import (
    get_country_config,
    get_data_dir,
    get_default_provider,
)
from src.kb_retriever import format_kb_context, retrieve
from src.llm_client import call_llm as gateway_call_llm

_NON_ALNUM_RE = re.compile(r"[^a-z0-9\s]")
_MULTI_SPACE_RE = re.compile(r"\s+")
_ORDER_ID_RE = re.compile(r"\b(DB\d{4,})\b", re.IGNORECASE)

_CACHE_FILLER_WORDS = {
    "a", "an", "are", "be", "can", "could", "daily", "brew", "do", "does",
    "for", "hello", "hey", "hi", "i", "is", "it", "kindly", "me", "my",
    "of", "please", "pls", "tell", "the", "to", "would", "you", "your",
}

_CACHE_STEMS = {
    "unopened": "unopen",
    "sealed": "unopen",
    "opened": "open",
    "opening": "open",
    "bottles": "bottle",
    "beans": "bean",
    "days": "day",
    "prices": "price",
    "cost": "price",
    "costs": "price",
    "orders": "order",
    "pregnant": "pregnancy",
    "medications": "medication",
    "allergies": "allergy",
    "allergens": "allergy",
    "making": "make",
    "preparing": "make",
    "prepare": "make",
    "lasts": "last",
    "lasting": "last",
}

_ENTITY_GROUPS: dict[str, tuple[str, ...]] = {
    "prod_classic": ("classic",),
    "prod_hazelnut": ("hazelnut", "hazlenut"),
    "prod_cold_brew": ("cold brew", "coldbrew"),
    "prod_instant": ("instant",),
    "prod_beans": ("bean", "beans", "french press", "pour over", "pour-over", "espresso"),
    "prod_decaf": ("decaf",),
    "prod_combo": ("combo", "bundle"),
    "prod_subscription": ("subscription", "subscribe", "monthly", "weekly"),
    "prod_bulk": ("bulk", "corporate", "gifting"),
    "offer_brew15": ("brew15",),
    "state_opened": ("opened", "opening"),
    "state_unopened": ("unopened", "sealed"),
    "temp_hot": ("hot", "boil"),
    "temp_cold": ("cold", "iced", "ice", "chilled"),
    "act_freeze": ("freeze", "freezer", "frozen"),
    "act_cancel": ("cancel", "modify", "address"),
    "act_return": ("return", "refund", "replace", "replacement"),
    "issue_damage": ("damaged", "damage", "leaked", "leak", "warm", "spoiled", "broken"),
    "med_pregnancy": ("pregnancy", "pregnant", "breastfeeding", "nursing"),
    "med_heart": ("heart", "blood pressure", "bp"),
    "med_medication": ("medication", "medicine", "doctor"),
    "med_allergy": ("allergy", "allergic", "allergen", "allergens", "nut", "nuts"),
    "diet_vegan": ("vegan", "gluten", "dairy", "sugar"),
    "pay_cod": ("cod", "cash on delivery"),
    "geo_dubai": ("dubai", "uae", "aed", "emirates"),
    "geo_india": ("india", "inr", "pin code", "pincode"),
}

_SKIP_EXCLUSION_RE = re.compile(
    r"\b("
    r"damag\w*|broken|leak\w*|warm|spoil\w*|melted|refund\w*|replac\w*|return\w*|"
    r"cancel\w*|modif\w*|address\s+change|cod|cash\s+on\s+delivery|"
    r"terrible|worst|scam|ridiculous|missing\s+item|wrong\s+item"
    r")\b",
    re.IGNORECASE,
)

_GENERAL_SHIPPING_POLICY_RE = re.compile(
    r"\b("
    r"how\s+long\s+(does|do|will|for)\s+(standard\s+)?(delivery|shipping|orders?)|"
    r"(delivery|shipping)\s+(take|time|sla|policy|fee|cost|charge)|"
    r"how\s+many\s+days\s+(does|for|to)\s+(deliver\w*|ship\w*)|"
    r"do\s+you\s+(ship|deliver)\s+to|free\s+shipping|when\s+do\s+orders\s+ship"
    r")\b",
    re.IGNORECASE,
)

_ORDER_STATUS_PATTERNS = (
    re.compile(r"\bwhere\s+(is|are)\s+(my\s+)?(order|package|parcel|shipment|coffee)\b", re.IGNORECASE),
    re.compile(r"\b(my\s+)?order\s+status\b", re.IGNORECASE),
    re.compile(r"\btrack\s+(my\s+)?(order|package|parcel|shipment)\b", re.IGNORECASE),
    re.compile(
        r"\b(order|package|parcel|shipment|coffee|delivery)\b.{0,30}\b"
        r"(hasn['’]?t|has\s+not|haven['’]?t|have\s+not|didn['’]?t|did\s+not|not)\s+"
        r"(arrived|delivered|reached|received|come)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(hasn['’]?t|has\s+not|haven['’]?t|didn['’]?t|not)\s+"
        r"(arrived|delivered|reached|received|come)\b.{0,25}\b(order|package|parcel|yet)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\bmera\s+(order|parcel|coffee)\b", re.IGNORECASE),
    re.compile(r"\border\s+(kaha|kahan|kidhar|kab|track|status)\b", re.IGNORECASE),
    re.compile(r"\b(kaha|kahan|kidhar)\s+(hai|gaya)\b.*\b(order|parcel|db\d{4,})\b", re.IGNORECASE),
    re.compile(r"\b(kab\s+tak|kab)\s+(milega|aayega|pahuchega)\b", re.IGNORECASE),
    re.compile(r"\babhi\s+tak\s+nahi\s+(aaya|mila|pahucha)\b", re.IGNORECASE),
)

_HINGLISH_MARKERS_RE = re.compile(
    r"\b(mera|meri|kaha|kahan|kidhar|kab|milega|aayega|aaya|nahi|abhi|tak|hai|karein|batao|pahuchega)\b",
    re.IGNORECASE,
)

_MEDICAL_ROUTER_RE = re.compile(
    r"\b("
    r"pregnan\w*|heart|blood\s+pressure|bp|diabet\w*|medicat\w*|medicin\w*|"
    r"doctor|physician|allerg\w*|tree[\s-]nut\w*|breastfeed\w*|nursing|lactat\w*|medical"
    r")\b",
    re.IGNORECASE,
)

_ANGRY_ROUTER_RE = re.compile(
    r"\b("
    r"terrible|worst|scam|ridiculous|leak\w*|spoil\w*|warm|refund\w*|"
    r"angry|broken|damag\w*|useless|pathetic|disappoint\w*|unacceptable|"
    r"fraud|awful|horrible|cheat\w*"
    r")\b",
    re.IGNORECASE,
)

_SYSTEM_TEMPLATE = """You are Brew Buddy, Daily Brew's friendly coffee assistant.
Answer concisely and accurately using ONLY the KB CONTEXT below.
- If KB CONTEXT has no answer or says "No matching KB entries found.", say you are not sure and offer to connect the customer to Daily Brew support.
- For pregnancy, heart, allergy, or medication questions, state Daily Brew is food not medicine, advise consulting a doctor, and never give medical advice.
- For damaged, leaked, or warm bottle complaints, empathize briefly and explain the 48-hour photo replacement or refund policy.
- Match the customer's language (English or Hinglish) warmly.

KB CONTEXT:
{kb_context}{country_overlay}"""


def _default_cache_db_path() -> Path:
    return get_data_dir() / "cache.db"


def _connect_cache(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS response_cache (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            country TEXT NOT NULL,
            norm_question TEXT NOT NULL,
            token_set_json TEXT NOT NULL,
            entities_json TEXT NOT NULL,
            numbers_json TEXT NOT NULL,
            answer TEXT NOT NULL,
            provider TEXT NOT NULL,
            model TEXT NOT NULL,
            retrieved_ids_json TEXT NOT NULL,
            orig_route TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(country, norm_question)
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_cache_country ON response_cache(country)")
    conn.commit()
    return conn


def normalize_question(text: str) -> str:
    """Normalize question text for exact and fuzzy cache keys."""
    lowered = _NON_ALNUM_RE.sub(" ", text.lower())
    return _MULTI_SPACE_RE.sub(" ", lowered).strip()


def extract_cache_signature(text: str) -> tuple[set[str], list[str], list[str]]:
    """Extract (content_tokens, sorted_entities, sorted_numbers) for entity-guarded fuzzy matching."""
    norm = normalize_question(text)
    raw_tokens = norm.split()
    content_tokens: set[str] = set()
    for tok in raw_tokens:
        if tok in _CACHE_FILLER_WORDS:
            continue
        stemmed = _CACHE_STEMS.get(tok, tok)
        content_tokens.add(stemmed)

    entities: list[str] = []
    padded = f" {norm} "
    raw_token_set = set(raw_tokens)
    for label, markers in _ENTITY_GROUPS.items():
        for marker in markers:
            if " " in marker:
                if f" {marker} " in padded:
                    entities.append(label)
                    break
            elif marker in raw_token_set:
                entities.append(label)
                break

    numbers = sorted(re.findall(r"\d+", norm))
    return content_tokens, sorted(set(entities)), numbers


def _cache_lookup(
    question: str,
    country: str,
    db_path: Path,
    fuzzy_threshold: float = 0.82,
) -> dict[str, Any] | None:
    norm_q = normalize_question(question)
    tokens, entities, numbers = extract_cache_signature(question)

    conn = _connect_cache(db_path)
    try:
        exact_row = conn.execute(
            """
            SELECT answer, retrieved_ids_json
            FROM response_cache
            WHERE country = ? AND norm_question = ?
            LIMIT 1
            """,
            (country, norm_q),
        ).fetchone()
        if exact_row is not None:
            return {
                "cache_hit": "exact",
                "answer": exact_row["answer"],
                "retrieved_ids": json.loads(exact_row["retrieved_ids_json"]),
            }

        # Fuzzy lookup requires >= 3 content tokens to avoid short-query collisions
        if len(tokens) < 3:
            return None

        rows = conn.execute(
            """
            SELECT token_set_json, entities_json, numbers_json, answer, retrieved_ids_json
            FROM response_cache
            WHERE country = ?
            """,
            (country,),
        ).fetchall()

        best_score = 0.0
        best_row: sqlite3.Row | None = None
        for row in rows:
            cand_entities = json.loads(row["entities_json"])
            cand_numbers = json.loads(row["numbers_json"])
            if cand_entities != entities or cand_numbers != numbers:
                continue
            cand_tokens = set(json.loads(row["token_set_json"]))
            if not cand_tokens:
                continue
            union_size = len(tokens | cand_tokens)
            if union_size == 0:
                continue
            jaccard = len(tokens & cand_tokens) / union_size
            if jaccard >= fuzzy_threshold and jaccard > best_score:
                best_score = jaccard
                best_row = row

        if best_row is not None:
            return {
                "cache_hit": "fuzzy",
                "answer": best_row["answer"],
                "retrieved_ids": json.loads(best_row["retrieved_ids_json"]),
            }
        return None
    finally:
        conn.close()


def _cache_store(
    question: str,
    country: str,
    answer_text: str,
    provider: str,
    model: str,
    retrieved_ids: list[str],
    route: str,
    db_path: Path,
) -> None:
    norm_q = normalize_question(question)
    tokens, entities, numbers = extract_cache_signature(question)
    now_iso = datetime.now(timezone.utc).isoformat()

    conn = _connect_cache(db_path)
    try:
        conn.execute(
            """
            INSERT INTO response_cache (
                country, norm_question, token_set_json, entities_json, numbers_json,
                answer, provider, model, retrieved_ids_json, orig_route, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(country, norm_question) DO UPDATE SET
                token_set_json = excluded.token_set_json,
                entities_json = excluded.entities_json,
                numbers_json = excluded.numbers_json,
                answer = excluded.answer,
                provider = excluded.provider,
                model = excluded.model,
                retrieved_ids_json = excluded.retrieved_ids_json,
                orig_route = excluded.orig_route,
                created_at = excluded.created_at
            """,
            (
                country,
                norm_q,
                json.dumps(sorted(tokens)),
                json.dumps(entities),
                json.dumps(numbers),
                answer_text,
                provider,
                model,
                json.dumps(retrieved_ids),
                route,
                now_iso,
            ),
        )
        conn.commit()
    finally:
        conn.close()


def detect_order_status_intent(question: str) -> tuple[bool, str | None]:
    """Detect personal order-status tracking queries (EN + Hinglish) without catching policy/complaints."""
    q = question.strip()
    if not q:
        return False, None

    if _SKIP_EXCLUSION_RE.search(q):
        return False, None

    order_match = _ORDER_ID_RE.search(q)
    order_id = order_match.group(1).upper() if order_match else None

    if _GENERAL_SHIPPING_POLICY_RE.search(q) and not order_id:
        return False, None

    if order_id is not None:
        return True, order_id

    for pattern in _ORDER_STATUS_PATTERNS:
        if pattern.search(q):
            return True, None

    return False, None


def _build_order_handover_reply(question: str, country_cfg: dict[str, Any], order_id: str | None) -> str:
    code = country_cfg["code"]
    if code == "IN" and _HINGLISH_MARKERS_RE.search(question):
        if order_id:
            return (
                f"Order ID {order_id} note kar liya hai — humari Daily Brew India support "
                "team aapke order ka live status turant check karegi!"
            )
        return country_cfg.get("hinglish_handover") or country_cfg["support_handover"]

    if order_id:
        if code == "AE":
            return (
                f"Got it — Order ID {order_id} noted. Our Dubai support team will check its status right away. / "
                f"تم تسجيل رقم طلبك {order_id} وسيساعدك فريق الدعم في دبي فوراً."
            )
        return (
            f"Got it — I've noted Order ID {order_id} and am handing this over to our "
            "Daily Brew India support team to check your order status right away."
        )
    return country_cfg["support_handover"]


def select_model_tier(question: str) -> str:
    """Route complex, medical, or angry escalation queries to 'big', else 'small'."""
    if _MEDICAL_ROUTER_RE.search(question):
        return "big"
    if _ANGRY_ROUTER_RE.search(question) or "!!" in question:
        return "big"

    q_lower = question.lower()
    word_count = len(question.split())
    if word_count > 16:
        return "big"
    if question.count("?") >= 2:
        return "big"
    if any(marker in q_lower for marker in (" vs ", " versus ", " compare ", "difference between")):
        return "big"
    return "small"


def answer(
    question: str,
    country: str = "IN",
    provider: str | None = None,
    bypass_cache: bool = False,
    cache_db_path: Path | None = None,
) -> dict[str, Any]:
    """Run the 4-stage optimized Brew Buddy pipeline and return full telemetry."""
    start_t = time.perf_counter()
    clean_q = (question or "").strip()
    if not clean_q:
        raise ValueError("Question must be a non-empty string.")

    country_cfg = get_country_config(country)
    country_code = country_cfg["code"]
    db_path = cache_db_path or _default_cache_db_path()

    # Stage 1: Persistent exact + entity-guarded fuzzy SQLite cache
    if not bypass_cache:
        cached = _cache_lookup(clean_q, country_code, db_path)
        if cached is not None:
            cache_hit = cached["cache_hit"]
            route = "cache_exact" if cache_hit == "exact" else "cache_fuzzy"
            return {
                "question": clean_q,
                "answer": cached["answer"],
                "country": country_code,
                "route": route,
                "provider": "none",
                "model": "cache",
                "fallback_used": False,
                "cache_hit": cache_hit,
                "skipped_llm": False,
                "retrieved_ids": cached["retrieved_ids"],
                "input_tokens": 0,
                "output_tokens": 0,
                "latency_s": round(time.perf_counter() - start_t, 4),
                "est_cost_inr": 0.0,
            }

    # Stage 2: Deterministic Skip-LLM order-status detector (EN + Hinglish)
    is_order_status, order_id = detect_order_status_intent(clean_q)
    if is_order_status:
        handover = _build_order_handover_reply(clean_q, country_cfg, order_id)
        return {
            "question": clean_q,
            "answer": handover,
            "country": country_code,
            "route": "skip_llm_order_status",
            "provider": "none",
            "model": "deterministic",
            "fallback_used": False,
            "cache_hit": "none",
            "skipped_llm": True,
            "retrieved_ids": [],
            "input_tokens": 0,
            "output_tokens": 0,
            "latency_s": round(time.perf_counter() - start_t, 4),
            "est_cost_inr": 0.0,
        }

    # Stage 3: Pure-Python local top-3 KB retrieval
    entries = retrieve(clean_q, top_k=3)
    retrieved_ids = [entry.id for entry in entries]
    kb_context = format_kb_context(entries)

    # Stage 4: Complexity / intent model routing (small vs big)
    tier = select_model_tier(clean_q)
    route = "big_model" if tier == "big" else "small_model"

    overlay_text = country_cfg.get("prompt_overlay", "").strip()
    country_overlay = f"\n\n{overlay_text}" if overlay_text else ""
    system_prompt = _SYSTEM_TEMPLATE.format(
        kb_context=kb_context,
        country_overlay=country_overlay,
    )

    requested_provider = (provider or get_default_provider()).strip().lower()
    llm_res = gateway_call_llm(
        system=system_prompt,
        user=clean_q,
        provider=requested_provider,
        tier=tier,
        temperature=0.2,
        max_tokens=1024,
    )

    # Stage 5: Cache successful LLM completion partitioned by country
    _cache_store(
        question=clean_q,
        country=country_code,
        answer_text=llm_res["text"],
        provider=llm_res["provider"],
        model=llm_res["model"],
        retrieved_ids=retrieved_ids,
        route=route,
        db_path=db_path,
    )

    return {
        "question": clean_q,
        "answer": llm_res["text"],
        "country": country_code,
        "route": route,
        "provider": llm_res["provider"],
        "model": llm_res["model"],
        "fallback_used": llm_res["fallback_used"],
        "cache_hit": "none",
        "skipped_llm": False,
        "retrieved_ids": retrieved_ids,
        "input_tokens": llm_res["input_tokens"],
        "output_tokens": llm_res["output_tokens"],
        "latency_s": round(time.perf_counter() - start_t, 3),
        "est_cost_inr": llm_res["est_cost_inr"],
    }

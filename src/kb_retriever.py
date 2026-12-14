"""Pure-Python BM25 + Hinglish synonym + keyword + fuzzy KB retriever for Daily Brew."""

from __future__ import annotations

import difflib
import math
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Iterable

from src.config_loader import get_kb_dir

_TOKEN_RE = re.compile(r"[a-z0-9]+")

_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "but", "by", "can", "could",
    "do", "does", "for", "from", "had", "has", "have", "he", "her", "here",
    "hey", "hi", "hello", "i", "if", "in", "into", "is", "it", "its", "just",
    "me", "my", "no", "not", "of", "on", "or", "our", "out", "please", "pls",
    "she", "so", "some", "tell", "that", "the", "their", "them", "there",
    "they", "this", "to", "us", "was", "we", "were", "what", "when", "where",
    "which", "who", "why", "will", "with", "would", "you", "your",
    # Hinglish filler particles
    "hai", "hain", "ho", "ka", "ke", "ki", "ko", "kya", "mein", "me", "pe",
    "par", "se", "aur", "ya", "bhi", "toh", "abhi", "tak", "kripya", "batao",
    "bataye", "hum", "aap", "ye", "woh",
}

_BRAND_FILLERS = {"daily", "brew", "dailybrew"}

_STEM_OVERRIDES = {
    "unopened": "unopen",
    "sealed": "unopen",
    "opened": "open",
    "opening": "open",
    "refrigerated": "refrigerat",
    "refrigerate": "refrigerat",
    "refrigerator": "refrigerat",
    "fridge": "refrigerat",
    "freeze": "freez",
    "frozen": "freez",
    "freezing": "freez",
    "bottles": "bottle",
    "beans": "bean",
    "roasted": "roast",
    "packs": "pack",
    "boxes": "box",
    "days": "day",
    "hours": "hour",
    "minutes": "minute",
    "prices": "price",
    "costs": "cost",
    "offers": "offer",
    "orders": "order",
    "deliveries": "deliver",
    "delivery": "deliver",
    "delivered": "deliver",
    "shipping": "ship",
    "shipped": "ship",
    "ships": "ship",
    "pregnant": "pregnancy",
    "medications": "medication",
    "medicine": "medicin",
    "medicines": "medicin",
    "conditions": "condition",
    "allergies": "allerg",
    "allergy": "allerg",
    "allergen": "allerg",
    "allergens": "allerg",
    "allergic": "allerg",
    "nuts": "nut",
    "tree": "tree",
    "leaked": "leak",
    "leaking": "leak",
    "damaged": "damag",
    "damage": "damag",
    "refunded": "refund",
    "refunds": "refund",
    "replaced": "replac",
    "replace": "replac",
    "returns": "return",
    "returned": "return",
    "cancelled": "cancel",
    "canceled": "cancel",
    "modified": "modifi",
    "modify": "modifi",
    "brewing": "brew",
    "brewed": "brew",
    "steeping": "steep",
    "drinking": "drink",
    "serving": "serv",
    "serve": "serv",
    "subscriptions": "subscrib",
    "subscription": "subscrib",
    "gifting": "gift",
    "gifts": "gift",
    "packs": "pack",
    "dissolves": "dissolv",
    "teaspoons": "teaspoon",
    "cups": "cup",
    "photos": "photo",
}

_HINGLISH_AND_SYNONYMS: dict[str, list[str]] = {
    "kitne": ["how", "many", "day"],
    "kitna": ["how", "much"],
    "kitni": ["how", "many"],
    "din": ["day"],
    "chalega": ["last", "finish", "refrigerat", "unopen", "day"],
    "chalegi": ["last", "finish", "refrigerat", "unopen", "day"],
    "tikega": ["last", "finish", "refrigerat", "unopen", "day"],
    "tikegi": ["last", "finish", "refrigerat", "unopen", "day"],
    "tikti": ["last", "finish", "refrigerat", "unopen", "day"],
    "expire": ["last", "finish", "unopen", "best", "before"],
    "expiry": ["last", "finish", "unopen", "best", "before"],
    "shelf": ["last", "finish", "unopen", "refrigerat"],
    "banaye": ["make", "brew", "steep", "mix", "recip"],
    "banate": ["make", "brew", "steep", "mix", "recip"],
    "banana": ["make", "brew", "steep", "mix", "recip"],
    "banane": ["make", "brew", "steep", "mix", "recip"],
    "banau": ["make", "brew", "steep", "mix", "recip"],
    "tareeka": ["make", "brew", "recip"],
    "kaise": ["how"],
    "ghar": ["home"],
    "paani": ["water"],
    "pani": ["water"],
    "doodh": ["milk"],
    "dudh": ["milk"],
    "thanda": ["cold", "chill", "ice"],
    "thandi": ["cold", "chill", "ice"],
    "garam": ["hot"],
    "garm": ["hot"],
    "daam": ["cost", "price", "mrp"],
    "keemat": ["cost", "price", "mrp"],
    "rate": ["cost", "price", "mrp"],
    "price": ["cost", "price", "mrp"],
    "coupon": ["promo", "code", "brew15", "discount"],
    "promo": ["promo", "code", "brew15", "discount"],
    "discount": ["promo", "discount", "off", "combo", "bundl", "subscrib"],
    "offer": ["promo", "discount", "combo", "bundl", "offer"],
    "kharab": ["damag", "warm", "leak", "refund", "replac"],
    "toot": ["damag", "leak", "refund", "replac"],
    "wapas": ["return", "refund"],
    "badalna": ["modifi", "address", "cancel"],
    "dil": ["heart", "condition", "doctor"],
    "dawai": ["medicin", "medication", "doctor"],
    "bp": ["heart", "condition", "medication", "doctor"],
    "diabet": ["sugar", "doctor"],
    "breastfeed": ["pregnancy", "doctor"],
    "nursing": ["pregnancy", "doctor"],
    "garbh": ["pregnancy", "doctor"],
    "decaf": ["decaf", "caffeine"],
    "pourover": ["pour", "over"],
    "latte": ["milk", "oat", "dilut"],
    "sasta": ["discount", "promo", "offer"],
    "fee": ["ship", "free", "499", "49"],
    "charge": ["ship", "free", "499", "49"],
}

_TOPIC_BONUS_RULES: list[tuple[set[str], dict[str, float]]] = [
    ({"pregnancy", "heart", "medication", "medicin", "doctor", "bp", "condition"}, {"kb-003": 2.4}),
    ({"allerg", "vegan", "gluten", "dairy", "nut", "tree"}, {"kb-018": 2.4}),
    ({"damag", "leak", "warm", "refund", "replac", "return", "broken", "spoil"}, {"kb-016": 2.5}),
    ({"cancel", "modifi", "address", "cod", "cash"}, {"kb-017": 2.4}),
    ({"brew15", "promo", "coupon", "code"}, {"kb-014": 2.5}),
    ({"combo", "bundl", "free", "499"}, {"kb-015": 1.8}),
    ({"subscrib", "bulk", "corpor", "gift", "month", "week"}, {"kb-020": 2.2}),
    ({"decaf", "caffeine", "mg", "400"}, {"kb-005": 1.6, "kb-013": 1.8}),
    ({"hazelnut"}, {"kb-007": 2.0, "kb-013": 0.8, "kb-018": 0.8}),
    ({"classic"}, {"kb-006": 2.0}),
    ({"instant", "teaspoon", "dissolv"}, {"kb-009": 1.6, "kb-010": 1.6}),
    ({"bean", "french", "press", "pour", "espresso", "grind", "chikmagalur"}, {"kb-008": 1.6, "kb-019": 1.6}),
    ({"unopen", "freez", "45"}, {"kb-012": 2.2}),
    ({"open", "refrigerat", "7", "last"}, {"kb-001": 1.8, "kb-012": 0.9}),
    ({"home", "steep", "coars", "12", "16", "make"}, {"kb-002": 1.8}),
    ({"serv", "ice", "milk", "oat", "boil", "dilut"}, {"kb-011": 1.6}),
    ({"ship", "deliver", "pin", "busi"}, {"kb-004": 1.8, "kb-015": 0.8}),
]


@dataclass(frozen=True)
class KBEntry:
    """Parsed knowledge base entry."""

    id: str
    topic: str
    text: str
    raw: str
    score: float = 0.0


def _stem_token(tok: str) -> str:
    if tok in _STEM_OVERRIDES:
        return _STEM_OVERRIDES[tok]
    if len(tok) > 5 and tok.endswith("ies"):
        return tok[:-3] + "y"
    if len(tok) > 5 and tok.endswith("ing"):
        return tok[:-3]
    if len(tok) > 4 and tok.endswith("s") and not tok.endswith("ss"):
        return tok[:-1]
    return tok


def tokenize(text: str, expand_synonyms: bool = False) -> list[str]:
    """Normalize, stem, filter stopwords, and optionally expand Hinglish/domain synonyms."""
    raw_tokens = _TOKEN_RE.findall(text.lower())
    out: list[str] = []
    for raw_tok in raw_tokens:
        if raw_tok in _STOPWORDS:
            continue
        if expand_synonyms and raw_tok in _HINGLISH_AND_SYNONYMS:
            for mapped in _HINGLISH_AND_SYNONYMS[raw_tok]:
                stem = _stem_token(mapped)
                if stem and stem not in _STOPWORDS:
                    out.append(stem)
        stem = _stem_token(raw_tok)
        if stem and stem not in _STOPWORDS:
            out.append(stem)
    return out


def _parse_kb_file(path: Path) -> KBEntry:
    raw = path.read_text(encoding="utf-8").strip()
    kb_id = path.stem
    topic = ""
    text_lines: list[str] = []
    in_text = False
    for line in raw.splitlines():
        if line.startswith("id:"):
            kb_id = line.split(":", 1)[1].strip()
            in_text = False
        elif line.startswith("topic:"):
            topic = line.split(":", 1)[1].strip()
            in_text = False
        elif line.startswith("text:"):
            text_lines.append(line.split(":", 1)[1].strip())
            in_text = True
        elif in_text:
            text_lines.append(line.strip())
    return KBEntry(id=kb_id, topic=topic, text=" ".join(text_lines).strip(), raw=raw)


@lru_cache(maxsize=4)
def load_kb_entries(kb_dir_str: str | None = None) -> tuple[KBEntry, ...]:
    """Load and parse all kb-*.txt files sorted by filename."""
    kb_dir = Path(kb_dir_str) if kb_dir_str else get_kb_dir()
    files = sorted(kb_dir.glob("kb-*.txt"))
    return tuple(_parse_kb_file(p) for p in files)


class _BM25Index:
    """Lightweight pure-Python BM25Okapi index over KB entries."""

    def __init__(self, entries: Iterable[KBEntry], k1: float = 1.5, b: float = 0.75) -> None:
        self.entries = list(entries)
        self.k1 = k1
        self.b = b
        self.doc_tokens: list[list[str]] = [
            tokenize(f"{entry.topic} {entry.text}", expand_synonyms=False)
            for entry in self.entries
        ]
        self.doc_token_sets: list[set[str]] = [set(toks) for toks in self.doc_tokens]
        self.doc_lens = [len(toks) for toks in self.doc_tokens]
        self.avg_dl = (sum(self.doc_lens) / len(self.doc_lens)) if self.doc_lens else 1.0

        self.df: dict[str, int] = {}
        for tok_set in self.doc_token_sets:
            for tok in tok_set:
                self.df[tok] = self.df.get(tok, 0) + 1

        self.n_docs = len(self.entries)
        self.idf: dict[str, float] = {
            tok: math.log(1.0 + (self.n_docs - freq + 0.5) / (freq + 0.5))
            for tok, freq in self.df.items()
        }
        self.vocab = sorted(self.df.keys())

    def score_all(self, query: str) -> list[tuple[KBEntry, float, int]]:
        q_tokens = tokenize(query, expand_synonyms=True)
        if not q_tokens:
            return []

        # Fuzzy-expand typos (len >= 4) that do not appear in KB vocabulary
        fuzzy_tokens: list[str] = []
        for tok in q_tokens:
            if tok not in self.df and len(tok) >= 4:
                matches = difflib.get_close_matches(tok, self.vocab, n=1, cutoff=0.82)
                fuzzy_tokens.extend(matches)

        all_q_tokens = q_tokens + fuzzy_tokens
        unique_q = set(all_q_tokens)
        non_brand_q = {t for t in unique_q if t not in _BRAND_FILLERS}

        # Precompute topic/keyword bonuses applicable to this query
        kb_bonuses: dict[str, float] = {}
        for trigger_set, bonus_map in _TOPIC_BONUS_RULES:
            if unique_q & trigger_set:
                for kb_id, bonus in bonus_map.items():
                    kb_bonuses[kb_id] = kb_bonuses.get(kb_id, 0.0) + bonus

        scored: list[tuple[KBEntry, float, int]] = []
        for idx, entry in enumerate(self.entries):
            d_toks = self.doc_tokens[idx]
            d_set = self.doc_token_sets[idx]
            dl = self.doc_lens[idx] or 1

            # Require meaningful non-brand token overlap so off-topic or missing-venue
            # queries mentioning only "daily brew" do not drag in unrelated entries.
            non_brand_overlap = len(non_brand_q & d_set)
            bonus = kb_bonuses.get(entry.id, 0.0)
            if non_brand_overlap == 0 and bonus == 0.0:
                continue

            bm25_score = 0.0
            tf_counts: dict[str, int] = {}
            for t in d_toks:
                tf_counts[t] = tf_counts.get(t, 0) + 1

            for q_tok in unique_q:
                if q_tok not in tf_counts:
                    continue
                tf = tf_counts[q_tok]
                idf = self.idf.get(q_tok, 0.0)
                denom = tf + self.k1 * (1.0 - self.b + self.b * (dl / self.avg_dl))
                bm25_score += idf * ((tf * (self.k1 + 1.0)) / denom)

            total_score = bm25_score + bonus
            if total_score > 0.0:
                scored.append(
                    (
                        KBEntry(
                            id=entry.id,
                            topic=entry.topic,
                            text=entry.text,
                            raw=entry.raw,
                            score=round(total_score, 4),
                        ),
                        total_score,
                        non_brand_overlap,
                    )
                )

        scored.sort(key=lambda item: item[1], reverse=True)
        return scored


@lru_cache(maxsize=4)
def _get_index(kb_dir_str: str | None = None) -> _BM25Index:
    entries = load_kb_entries(kb_dir_str)
    return _BM25Index(entries)


def retrieve(
    query: str,
    top_k: int = 3,
    min_score: float = 1.0,
    kb_dir: Path | None = None,
) -> list[KBEntry]:
    """Return top-k relevant KB entries, or [] if query has no relevant KB match."""
    if not query or not query.strip():
        return []
    kb_dir_str = str(kb_dir) if kb_dir else None
    index = _get_index(kb_dir_str)
    ranked = index.score_all(query)
    if not ranked:
        return []

    filtered = [entry for entry, score, _ in ranked if score >= min_score]
    return filtered[:top_k]


def format_kb_context(entries: list[KBEntry]) -> str:
    """Format retrieved KB entries concisely for the LLM prompt."""
    if not entries:
        return "No matching KB entries found."
    return "\n".join(f"[{e.id} | {e.topic}] {e.text}" for e in entries)

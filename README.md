# Daily Brew — Brew Buddy AI & Support Order Desk

Customer-facing AI assistant (**Part B — Brew Buddy**) and internal **"Where Is My Order?" Support Desk** (**Part C**) for **Daily Brew**, a D2C specialty coffee brand operating in **India (`IN`, ₹)** and **Dubai / UAE (`AE`, AED)**.

- **Backend**: Python 3.13, FastAPI, Uvicorn, Pydantic v2, `httpx`, SQLite3 (WAL mode + B-tree indexes)
- **Frontend**: Plain React 18 JS + Vite 6 + vanilla CSS (`tokens.css`, `global.css`) — **Modern Playful Café** UI (no TypeScript)
- **LLM Gateway**: Multi-provider routing & auto-fallback across **Groq** (`openai/gpt-oss-120b`, `qwen/qwen3.8-27b`), **Gemini** (`gemini-3-flash-preview`, `gemini-3.5-flash-lite`), and **TokenRouter** (`deepseek/deepseek-v4.1-flash-1017-free`)

---

## Quick Start (< 5 Minutes)

### 1. Prerequisites
- Python **3.13+** and Node.js **20+** (`npm`)
- At least one LLM API key (`GROQ_API_KEY` recommended for running the Part B benchmark; `GEMINI_API_KEY` and `TOKENROUTER_API_KEY` optional for provider switching/fallback)

### 2. Backend Setup
```bash
# Clone / enter the repository
cd brewbuddy

# Create & activate virtualenv, install pinned dependencies
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Configure local secrets (never commit .env)
cp .env.example .env
# Edit .env and add your GROQ_API_KEY (and optional GEMINI_API_KEY / TOKENROUTER_API_KEY)

# Generate deterministic Part C CSVs (1,000 orders + 50 tickets) & build SQLite DB
python3 -m src.generate_data
python3 -m src.db --rebuild
```

### 3. Frontend Setup & Run Both Servers
```bash
# Terminal 1 — Start FastAPI backend on http://127.0.0.1:8000
python3 -m uvicorn src.api:app --reload --host 127.0.0.1 --port 8000

# Terminal 2 — Install UI dependencies & start Vite dev server on http://127.0.0.1:5173
cd frontend
npm install
npm run dev -- --host 127.0.0.1 --port 5173
```
Open **`http://127.0.0.1:5173`** in your browser. Vite proxies `/api/*` directly to FastAPI (`127.0.0.1:8000`).

> **Single-server production preview**: run `cd frontend && npm run build`, then start `python3 -m uvicorn src.api:app --host 127.0.0.1 --port 8000` — FastAPI automatically serves `frontend/dist/` at `http://127.0.0.1:8000/`.
>
> **Reference date note**: Synthetic Part C order/ticket timestamps end at `2026-12-14T15:00:00`. Set `BREW_REF_NOW=2026-12-14T15:00:00Z` when launching Uvicorn if demonstrating historical `shipped_over_7d` counts after December 2026.

### 4. Re-run Part B Baseline & LLM-Judge Benchmark
```bash
# Run exact PDF naive baseline -> results_baseline.json & eval/results_baseline.json
python3 baseline.py

# Run full Baseline vs. Brew Buddy 15-question cold benchmark + cache probe + LLM judge
python3 -m src.eval_runner
```

---

## Part B — Brew Buddy Cost & Quality Optimization

### Step 5 Results Table (Measured via Groq + LLM-as-a-Judge)
Measured across all **15 questions** in `eval/questions.txt` against `eval/expected.md` (`eval/judge_report.json`, cold pass with `bypass_cache=True` so retrieval, Skip-LLM, and model routing are measured honestly without inflating savings via repeated prompts):

| Version | Model(s) | Avg input tokens | Avg output tokens | Est. cost per 1,000 questions (₹) | Avg latency (s) | Good answers (out of 15) |
|---|---|---:|---:|---:|---:|---:|
| **Baseline** (`baseline.py`) | `openai/gpt-oss-120b` (Groq Big) | `1169.3` | `199.6` | `₹27.20` | `1.58s` | `12/15` (avg `4.6/5`) |
| **Mine (`src/brew_buddy.py`)** | `qwen/qwen3.8-27b` (7) · `openai/gpt-oss-120b` (6) · Skip-LLM (2) | `261.9` (**-77.6%**) | `90.2` (**-54.81%**) | `₹7.05` (**-74.05%**) | `0.8s` (**-49.37%**) | **`15/15`** (avg `5.0/5`, **+3** delta) |

**Why quality jumped from `12/15` to `15/15` while cutting tokens and cost:**
- **Q6** (*"Mera order DB10231 kab tak milega, kaha hai?"*): Baseline replied in Devanagari Hindi without echoing `DB10231` (judge `3/5`); Brew Buddy's deterministic Hinglish Skip-LLM handover echoed `DB10231` in `0.0002s` at `0` tokens (`5/5`).
- **Q10** (*"ghar pe cold brew kaise banaye?"*): Baseline responded in Hindi script instead of Hinglish (`3/5`); Brew Buddy's concise prompt + Hinglish retrieval answered accurately in Hinglish (`5/5`).
- **Q13** (*"How long does delivery take for standard orders?"*): Baseline omitted the `1–2 business days` dispatch window (`3/5`); Brew Buddy retrieved `kb-004` cleanly and stated both `1–2 business days` ship time and `3–7 business days` delivery (`5/5`).

### INR Cost Accounting Formula & Model Rates (`config/pricing.json`)
All per-1,000-question estimates in `src/llm_client.py` and `eval/judge_report.json` use:

```text
est_cost_per_1k_inr = ((avg_in_tokens * rate_in + avg_out_tokens * rate_out) / 1_000_000) * 92.15 * 1000
```

where `usd_to_inr = 92.15` (live USD→INR rate at time of writing, owner-verified) and model rates (`USD / 1M tokens`) are configured in `config/pricing.json`:

| Provider | Model | Tier | Input ($ / 1M) | Output ($ / 1M) |
|---|---|---|---:|---:|
| Groq | `openai/gpt-oss-120b` | `big` / `judge` | `$0.15` | `$0.60` |
| Groq | `qwen/qwen3.8-27b` | `small` | `$0.08` | `$0.24` |
| Groq | `openai/gpt-oss-20b` | `small` | `$0.075` | `$0.30` |
| Gemini | `gemini-3-flash-preview` | `big` | `$0.15` | `$0.60` |
| Gemini | `gemini-3.5-flash-lite` | `small` | `$0.075` | `$0.30` |
| TokenRouter | `deepseek/deepseek-v4.1-flash-1017-free` | `small` (fallback) | `$0.00` | `$0.00` |

### The 4 Pipeline Optimizations (`src/brew_buddy.py`)
1. **Persistent SQLite Exact + Entity-Guarded Fuzzy Cache (`data/cache.db`)**: Partitioned by `country` (`IN` vs `AE`). Normalizes whitespace/punctuation for `cache_exact` hits, and computes token-set Jaccard (`>= 0.82`) **with strict product-entity and numeric parity** (`cache_fuzzy`) so `"cold brew"` never collides with `"instant coffee"`. Measured in `eval/judge_report.json` (`summary.cache_probe`):
   - Exact repeat (`"How do I make cold brew at home?"`): `cache_exact`, `0` tokens, `0.0004s`, `₹0.0`
   - Fuzzy paraphrase (`"How can I make cold brew at home please?"`): `cache_fuzzy`, `0` tokens, `0.0003s`, `₹0.0`
   - Negative entity guard (`"How do I make instant coffee at home?"`): `cache_hit="none"`, routed safely to `small_model` (`306` input tokens)
2. **Deterministic Skip-LLM Order-Status Detector (EN + Hinglish)**: Intercepts personal tracking queries (e.g. `"My order hasn't arrived yet, where is it?"`, `"Mera order DB10231 kab tak milega, kaha hai?"`) for `0` tokens and localized handover (`0.0002s`–`0.0007s`), while explicitly excluding general shipping policy questions and damaged/refund complaints.
3. **Pure-Python Top-3 KB Retrieval (`src/kb_retriever.py`)**: Combines BM25Okapi (`k1=1.5, b=0.75`), Hinglish-to-English synonym expansion (`kitne din`, `chalega`, `banaye`, `daam`), topic bonuses, `difflib` fuzzy typo recovery, and a non-brand overlap guard (off-topic queries like *"Who won the IPL?"* or *"cafe in Indiranagar Bangalore"* inject `"No matching KB entries found."` instead of wasting KB tokens).
4. **Complexity & Intent Model Router + Multi-Provider Auto-Fallback**: Medical/pregnancy/allergy, angry/leak/refund/`!!` complaints, long (`> 16` words), multi-question (`>= 2` `?`), or comparison (`vs`/`compare`) queries route to the **Big** model; routine queries route to the **Small** model. `src/llm_client.py` handles 1x transient retry (`429`/`5xx`/timeout), `<think>` block stripping, and cross-provider fallback (`groq` <-> `gemini` -> `tokenrouter`).

---

## Part B Bonus — Multi-Country Launch (Dubai / `AE`) Without KB Duplication

Rather than duplicating `kb/kb-001.txt`..`kb/kb-020.txt` per market, universal product knowledge (brewing ratios, storage temperatures, caffeine, dietary/allergen facts) stays in the single `kb/` directory while **`config/countries.json`** supplies country overlays:

- **`IN` (India)**: Currency `INR` (`₹540` Classic Cold Brew 6-pack, `₹580` Hazelnut, `₹399` Beans 250g, `₹249` Instant 100g), `1–2` business days ship / `3–7` business days delivery, English + Hinglish handover.
- **`AE` (Dubai / UAE)**: Currency `AED` (`AED 28` Classic 6-pack, `AED 30` Hazelnut, `AED 22` Beans 250g, `AED 15` Instant 100g), `1 business day` dispatch from the Dubai hub with **same-day delivery in Dubai** (before 2 PM GST), next-day across all UAE Emirates, free shipping above `AED 80`, and bilingual English/Arabic greeting & handover (`"Ahlan! Welcome to Daily Brew Dubai (أهلاً بك في Daily Brew دبي)."`).

When `country="AE"`, `src/brew_buddy.py` injects the compact `prompt_overlay` from `config/countries.json` into the system prompt and partitions `data/cache.db` by `country` so `IN` and `AE` responses never leak across regions.

---

## Part C — "Where Is My Order?" Support Desk & 1-Lakh Order Scaling

### What Was Built (`src/generate_data.py`, `src/db.py`, `src/api.py`, `SupportDeskTab.jsx`)
- **Realistic Seeded Datasets**: `data/orders.csv` (`1,000` rows, `DB10231..DB11230` with PDF rows `DB10231..DB10234` verbatim at top) and `data/tickets.csv` (`50` rows, `T501..T550` with `T501..T502` verbatim at top; `40` open + `10` resolved, including a zero-order fallback case `9876599999`).
- **Unified Search (`GET /api/support/orders/search?q=`)**: Looks up customers by **Phone**, **Order ID**, or **AWB** and returns all customer orders **newest-first** (e.g., searching `9876500011` returns Asha R's `DB10233` from `2026-11-25` before `DB10231` from `2026-11-20`).
- **Urgent Operational Flags (`GET /api/support/flags`)**:
  - `shipped_over_7d`: Orders dispatched (`shipped_at`, derived deterministically at seed time as `created_at` + 0–2 days since the CSV schema has no ship date) more than 7 days ago and still in `shipped` status (`78` orders relative to `2026-12-14`).
  - `multi_open_tickets`: Customers with `> 1` open ticket (`8` multi-ticket customers).
- **Editable Replies & SQLite Persistence (`POST /api/support/tickets/{ticket_id}/reply`)**: Pre-fills status-specific replies (`packed`, `shipped`, overdue `shipped_over_7d`, `delivered`, `returned`, and `no_order` fallback); clicking **Send & Resolve** saves `reply_text`, `replied_at`, and `status='resolved'` atomically in `data/brewbuddy.db`.

### Scaling Question: *If we had 1 lakh (100,000) orders, would search still be fast? Which data structure or database index would you use, and why?*

**Yes — lookup stays fast (< 5 ms) if we move off naive linear CSV scans (`O(N)`) onto indexed SQLite B-tree lookups (`O(log N)`).**

- **Why naive CSV fails at 100,000 orders**: Scanning `orders.csv` row-by-row requires parsing 100,000 lines on every lookup (`O(N)`), degrading latency to tens/hundreds of milliseconds per request and burning CPU under concurrent agents.
- **Data structure & indexes used (`src/db.py`)**: SQLite stores tables and secondary indexes as **balanced multi-way B-trees** (4 KB pages holding dozens to ~200 keys per node). With **100,000 rows**, locating an exact key requires only `log₂(100,000) ≈ 17` binary comparisons across **3–4 B-tree page hops** instead of 100,000 row scans. `src/db.py` creates:
  - `sqlite_autoindex_orders_1` — `PRIMARY KEY COLLATE NOCASE` on `orders(order_id)`
  - `idx_orders_phone` — B-tree index on `orders(customer_phone)`
  - `idx_orders_awb` — B-tree index on `orders(awb)` (inherits `COLLATE NOCASE`)
  - `idx_orders_created` — B-tree index on `orders(created_at DESC)`
  - `idx_orders_status_created` — composite B-tree index on `orders(status, created_at)`
  - `idx_orders_status_shipped` — composite B-tree index on `orders(status, shipped_at)` for `shipped_over_7d` range queries
  - `idx_tickets_phone_status` — covering B-tree index on `tickets(customer_phone, status)` for open-ticket counts
- **Verified Query Plans (`EXPLAIN QUERY PLAN` on `data/brewbuddy.db`)**:
  - Phone search -> `SEARCH orders USING INDEX idx_orders_phone (customer_phone=?)`
  - AWB search (case-insensitive) -> `SEARCH orders USING INDEX idx_orders_awb (awb=?)`
  - Order ID search -> `SEARCH orders USING INDEX sqlite_autoindex_orders_1 (order_id=?)`
  - Overdue shipped scan -> `SEARCH orders USING INDEX idx_orders_status_shipped (status=? AND shipped_at<?)`
  - Open ticket counts -> `SCAN tickets USING COVERING INDEX idx_tickets_phone_status`

---

## What I'd Do Next With Another Week

1. **Composite covering index & SQL-side ticket filtering**: Replace `idx_orders_phone(customer_phone)` with `idx_orders_phone_created(customer_phone, created_at DESC)` to eliminate the temporary sort (`USE TEMP B-TREE FOR ORDER BY`) on repeat buyers, and push `shipped_over_7d` / `multi_open_tickets` filtering + `LIMIT`/`OFFSET` inside `src/db.py:list_tickets` into SQL before ticket volume grows past a few thousand rows.
2. **Auth, rate limiting & courier webhooks**: Add agent SSO/JWT auth and per-IP/session rate limiting on `POST /api/chat`, plus background Delhivery/BlueDart/UAE courier webhook sync so `status` and tracking scans stay live instead of static CSV imports.
3. **Production DB & semantic cache scaling**: Move from single-file SQLite WAL to PostgreSQL (with B-tree + `pg_trgm` indexes for partial name/item search) if multi-writer support traffic grows, and back `data/cache.db` with FTS5 or lightweight embeddings if cached distinct FAQs exceed ~10,000 entries.
4. **Automated CI regression suite & UAE Arabic review**: Add fast CI checks covering `kb_retriever` top-3 accuracy, entity-guard cache invariants, SQLite query plans, and API contract schemas, and review Dubai Arabic handover/responses with a native speaker.

---

## Repository Deliverables Note

- Included in this repository: `AGENTS.md`, `README.md`, `.env.example`, `baseline.py`, `src/`, `config/`, `kb/`, `data/`, `eval/`, `frontend/`, and `tasks/`.
- `.env` is strictly gitignored (keys are never committed or logged).
- Prompt/AI interaction logs (`ai-logs`) are exported separately, and `AI_NOTES.md` is intentionally left untouched for the human author.

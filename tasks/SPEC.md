# Specification: Daily Brew — Brew Buddy AI & Support Order Desk

> Authoritative single source of truth for Daily Brew Part B (`Brew Buddy` cost/quality optimization + country localization) and Part C (`"Where is my order?"` internal support tool). All downstream backend, LLMOps, and frontend work MUST conform verbatim to these contracts.

---

## 0. Capability Map & Dependency Graph

| Module ID | Responsibility | Depends On |
|---|---|---|
| `kb-data` | Knowledge base (`kb/kb-001.txt`..`kb-020.txt`), `config/countries.json`, `config/pricing.json`, `.env.example`, `.gitignore`, `AGENTS.md` | — |
| `llm-gateway` | Multi-provider LLM HTTP client (Groq, Gemini, TokenRouter), fallback chain, token & INR cost accounting | `kb-data` |
| `brew-buddy-engine` | PDF `baseline.py` + `src/brew_buddy.py` (BM25/keyword/Hinglish/fuzzy top-3 retrieval, Skip-LLM order detector, SQLite cache, small/big model router, country overlay) | `kb-data`, `llm-gateway` |
| `eval-benchmark` | 15-question `eval/questions.txt`, `eval/expected.md`, `src/eval_runner.py` -> `results_baseline.json`, `eval/results_*.json`, `eval/judge_report.json` | `brew-buddy-engine` |
| `support-data` | `src/generate_data.py` -> `data/orders.csv` (~1,000 rows) & `data/tickets.csv`, `src/db.py` (SQLite schema, B-tree indexes, search, flags, reply persistence) | `kb-data` |
| `api-server` | FastAPI app (`src/api.py`) exposing REST endpoints, consistent error envelopes, validation, security headers, static UI serving | `brew-buddy-engine`, `eval-benchmark`, `support-data` |
| `cafe-ui` | React (plain JS, Vite) Modern Playful Café UI (`frontend/`), custom assets (`frontend/public/assets/`), Brew Buddy AI & Eval Lab tab, Support Desk tab | `api-server` |

**Build Order (DAG):**
`kb-data` → (`llm-gateway` ‖ `support-data`) → `brew-buddy-engine` → `eval-benchmark` → `api-server` → `cafe-ui`

*(Note: Once `tasks/SPEC.md` is locked, `support-data`, `llm-gateway`+`brew-buddy-engine`, and `cafe-ui` scaffolding/assets can proceed in parallel against this contract.)*

---

## 1. Objective

Daily Brew (a D2C specialty coffee brand selling cold brew, coffee beans, and instant coffee) currently suffers from two operational bottlenecks:
1. **Part B — Brew Buddy AI**: The naive `baseline.py` pastes all KB documents into every prompt and hits a large expensive LLM on every turn. We will cut token usage and cost per 1,000 questions dramatically **without degrading answer quality**, prove the improvement numerically with a 15-question benchmark + LLM-as-a-judge report, and support multi-country launch (`IN` and `AE` / Dubai) via config without duplicating KB files.
2. **Part C — "Where Is My Order?" Support Desk**: Support agents manually search order spreadsheets and write repetitive replies. We will generate realistic ~1,000-row order and ticket datasets, index them in SQLite for O(log N) lookup by phone/order ID/AWB, surface urgent flags (`shipped_over_7d`, `multi_open_tickets`), pre-fill status-based editable replies, and persist ticket resolutions.

### Surfaced Assumptions
1. Local Python runtime is Python 3.13 (`python3 --version` -> `3.13.0`) and Node runtime is Node 20 (`v20.20.0`) with npm `11.17.0`.
2. `.env` already exists at repo root with live provider keys; `.env` MUST remain untracked and unread in specs/commits.
3. No authentication layer is required for this internal demo tool, though strict CORS, input validation, parameterized SQL, and security headers are enforced.
4. `ref_now` defaults to current UTC time (`2026-12-14` during assignment delivery) with an optional `BREW_REF_NOW` ISO timestamp override for deterministic verification.

---

## 2. Tech Stack

- **Backend**: Python 3.13, FastAPI, Uvicorn, Pydantic v2, `httpx`, `python-dotenv`, SQLite3 (stdlib `sqlite3`)
- **Retrieval & Caching**: Pure-Python BM25 + keyword + Hinglish synonym expansion + `difflib`/Jaccard fuzzy matching (no heavyweight external vector DB or ML framework required)
- **Frontend**: React 18/19 (**plain JavaScript `.jsx`/`.js` — STRICTLY NO TypeScript**), Vite 6, vanilla modular CSS with custom design tokens
- **LLMs (Verified Live Configuration)**:
  - **Groq (Primary benchmark provider)**: Big = `openai/gpt-oss-120b`, Small = `qwen/qwen3.8-27b` (also support `openai/gpt-oss-20b`), Judge = `openai/gpt-oss-120b`
  - **Gemini (Secondary / UI provider with auto-fallback)**: Big = `gemini-3-flash-preview`, Small = `gemini-3.5-flash-lite`
  - **TokenRouter (Fallback via `https://api.tokenrouter.com/v1`)**: `deepseek/deepseek-v4.1-flash-1017-free`

---

## 3. Commands

```bash
# Backend environment setup
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Generate Part C datasets (~1,000 orders + tickets) and initialize/rebuild SQLite DB
python -m src.generate_data
python -m src.db --rebuild

# Run Part B baseline (exact PDF script) & full comparative benchmark + LLM judge
python baseline.py
python -m src.eval_runner

# Start FastAPI backend (port 8000)
uvicorn src.api:app --reload --host 127.0.0.1 --port 8000

# Frontend setup & dev/build (port 5173, proxies /api -> http://127.0.0.1:8000)
cd frontend && npm install
npm run dev
npm run build
```

---

## 4. Project Structure

```text
brewbuddy/
├── .env                        # Local secrets (GITIGNORED — NEVER commit or read raw values)
├── .env.example                # Committed template of required env vars (no secrets)
├── .gitignore                  # Ignores .env, .venv/, data/*.db*, node_modules/, frontend/dist/
├── AGENTS.md                   # Repo rules & context for AI coding agents
├── README.md                   # <5-min setup, Part B results table, cost formula, Dubai bonus, 1-lakh index note
├── requirements.txt            # Pinned Python dependencies
├── baseline.py                 # Exact PDF starter contract (load_kb, SYSTEM_PROMPT, call_llm, answer, __main__)
├── results_baseline.json       # Generated by baseline.py __main__
├── config/
│   ├── countries.json          # IN & AE localization rules (currency, SLA, greetings, handover)
│   └── pricing.json            # Model token rates (USD/1M) & USD->INR conversion (92.15)
├── kb/
│   └── kb-001.txt .. kb-020.txt # 20 KB entries (exact kb-001..005 + 15 domain entries)
├── data/
│   ├── orders.csv              # ~1,000 rows (DB10231..DB10234 preserved verbatim first)
│   ├── tickets.csv             # T501..T502 preserved verbatim + realistic tickets through 2026-12-14
│   ├── brewbuddy.db            # SQLite DB for orders & tickets (auto-seeded from CSVs if missing)
│   └── cache.db                # Persistent SQLite exact + fuzzy response cache
├── eval/
│   ├── questions.txt           # 15 evaluation questions covering all edge cases
│   ├── expected.md             # 1-line expected criteria per question (1..15)
│   ├── results_baseline.json   # Baseline benchmark raw output
│   ├── results_optimized.json  # Optimized Brew Buddy benchmark raw output
│   └── judge_report.json       # Summary table metrics + per-question LLM-as-a-judge scores
├── src/
│   ├── __init__.py
│   ├── config_loader.py        # Loads .env settings, config/countries.json, config/pricing.json
│   ├── kb_retriever.py         # KB parser + pure-Python BM25/keyword/Hinglish/fuzzy top-3 retrieval
│   ├── llm_client.py           # Unified Groq/Gemini/TokenRouter client with auto-fallback & cost calc
│   ├── brew_buddy.py           # Optimized pipeline (cache -> skip-LLM -> retrieve -> route -> LLM)
│   ├── eval_runner.py          # Runs baseline vs optimized + LLM judge -> eval/judge_report.json
│   ├── generate_data.py        # Deterministic generator for data/orders.csv & data/tickets.csv
│   ├── db.py                   # SQLite schema, B-tree indexes, search, flags, reply persistence
│   └── api.py                  # FastAPI REST API + validation + error handling + static fallback
├── frontend/
│   ├── package.json
│   ├── vite.config.js          # Dev proxy /api -> http://127.0.0.1:8000
│   ├── index.html
│   ├── public/assets/          # Custom café illustrations/images
│   └── src/
│       ├── main.jsx
│       ├── App.jsx
│       ├── styles/             # tokens.css + global.css (Modern Playful Café palette & fonts)
│       ├── api/client.js       # Typed-style JSDoc fetch wrapper handling { error } envelope
│       └── components/
│           ├── Header.jsx
│           ├── BrewBuddyTab.jsx
│           ├── EvalPanel.jsx
│           └── SupportDeskTab.jsx
└── tasks/
    ├── SPEC.md
    ├── plan.md
    └── todo.md
```

---

## 5. Exact Data, Config & Algorithm Contracts

### 5.1 `.env.example` (Exact Keys)
```dotenv
GROQ_API_KEY=your_groq_api_key_here
GEMINI_API_KEY=your_gemini_api_key_here
TOKENROUTER_API_KEY=your_tokenrouter_api_key_here
DEFAULT_PROVIDER=groq
GROQ_BIG_MODEL=openai/gpt-oss-120b
GROQ_SMALL_MODEL=qwen/qwen3.8-27b
GEMINI_BIG_MODEL=gemini-3-flash-preview
GEMINI_SMALL_MODEL=gemini-3.5-flash-lite
TOKENROUTER_MODEL=deepseek/deepseek-v4.1-flash-1017-free
TOKENROUTER_BASE_URL=https://api.tokenrouter.com/v1
JUDGE_MODEL=openai/gpt-oss-120b
```

### 5.2 Knowledge Base (`kb/kb-001.txt` .. `kb/kb-020.txt`)
Every file contains 3 lines (`id`, `topic`, `text`):
```text
id: kb-001
topic: storage
text: Keep Daily Brew cold brew refrigerated at 2–6°C. Once opened, finish within 7 days. Store coffee beans in an airtight container away from sunlight; use within 4 weeks of opening.
```
- **`kb-001`..`kb-005`**: MUST preserve the exact PDF text verbatim (`kb-001` storage, `kb-002` brewing, `kb-003` health-safety, `kb-004` orders, `kb-005` caffeine).
- **`kb-006`..`kb-020` (15 new entries)** across all 7 topics (`brewing`, `storage`, `caffeine`, `products`, `offers`, `orders`, `health-safety`):
  - `kb-006` (`products`): Classic Cold Brew 200 ml × 6 pack — price ₹540 (MRP ₹600), 100% Arabica medium-dark roast, notes of dark chocolate and caramel, zero added sugar.
  - `kb-007` (`products`): Hazelnut Cold Brew 200 ml × 6 pack — price ₹580 (MRP ₹640), natural roasted hazelnut flavor, smooth finish, zero refined sugar.
  - `kb-008` (`products`): Daily Brew Roasted Coffee Beans 250g — price ₹399 (whole bean or French Press / Pour-Over / Espresso grind), single-estate Chikmagalur Arabica.
  - `kb-009` (`products`): Daily Brew Freeze-Dried Instant Coffee 100g — price ₹249, dissolves cleanly in cold or hot water/milk in 10 seconds.
  - `kb-010` (`brewing`): Instant Coffee iced/hot recipe — mix 1–2 teaspoons (2g) with 180 ml hot or chilled water/milk; add ice and sweetener to taste.
  - `kb-011` (`brewing`): Serving Cold Brew — shake gently, serve chilled over ice straight from the bottle, or dilute 3:1 with milk/oat milk for an iced latte. Do not boil cold brew.
  - `kb-012` (`storage`): Unopened Daily Brew cold brew bottles keep fresh refrigerated for up to 45 days (check bottle neck best-before date). Do not freeze bottles.
  - `kb-013` (`caffeine`): Safe daily adult caffeine reference & decaf disclosure — general adult guidance is up to ~400 mg/day; Daily Brew currently does not sell decaf; Hazelnut Cold Brew also has ~150 mg per 200 ml bottle.
  - `kb-014` (`offers`): Active promo code `BREW15` gives flat 15% off sitewide (min order ₹499, single use per order, cannot stack with pack-of-3 bundle discounts).
  - `kb-015` (`offers`): Cold Brew Combo Bundle — Buy 2 six-packs and get ₹100 automatic cart discount (no code required); free standard shipping on orders ₹499+ (₹49 shipping below ₹499).
  - `kb-016` (`orders`): Returns, replacements & damaged/warm deliveries — perishable cold brew cannot be returned once opened, but damaged, leaked, or warm-on-arrival bottles are replaced free or refunded within 48 hours of delivery when photos are shared with support.
  - `kb-017` (`orders`): Cancellation & address change policy — orders can be modified or cancelled within 2 hours of placement or before status becomes `shipped`; COD available up to ₹2,000.
  - `kb-018` (`health-safety`): Allergens & dietary info — Daily Brew black cold brew, beans, and instant coffee are 100% vegan, gluten-free, dairy-free, and sugar-free; Hazelnut Cold Brew uses natural flavor extract (trace tree-nut sensitive customers should consult their doctor).
  - `kb-019` (`brewing`): French Press & Pour-Over bean recipe — use 15g medium-coarse ground Daily Brew beans per 250 ml water at 92–96°C, brew 4 minutes (French Press) or 2:45–3:15 minutes (Pour-Over).
  - `kb-020` (`products`): Subscription & bulk/corporate gifting — weekly/bi-weekly/monthly cold brew plans save 10% automatically and can be paused anytime; corporate bulk packs (20+ boxes) handled via `support@dailybrew.example`.

*(Note: Keep `kb/` strictly containing `kb-001.txt`..`kb-020.txt` only so `baseline.py`'s `glob.glob("kb/*")` reads cleanly.)*

### 5.3 `config/countries.json` (Multi-Country Without KB Duplication)
- Single shared KB (`kb/*.txt`) stores universal coffee facts (`brewing`, `storage`, `caffeine`, `health-safety`, core products).
- `config/countries.json` stores country-specific overlays for `"IN"` and `"AE"`:
  - **`IN`**: `name: "India"`, `currency_code: "INR"`, `currency_symbol: "₹"`, `languages: ["en", "hinglish"]`, `shipping_sla: "Orders ship in 1–2 business days. Standard delivery takes 3–7 business days depending on pin code. Free shipping on ₹499+ (₹49 below)."`, `catalog_prices: { "classic_cold_brew_6pk": "₹540", "hazelnut_cold_brew_6pk": "₹580", "beans_250g": "₹399", "instant_coffee_100g": "₹249" }`, `greeting: "Hey there! Welcome to Daily Brew India."`, `support_handover: "Please share your Order ID (e.g. DB10231) and our Daily Brew India support team will check this right away."`, `hinglish_handover: "Kripya apna Order ID (jaise DB10231) share karein — humari Daily Brew support team turant check karegi!"`.
  - **`AE`**: `name: "Dubai / UAE"`, `currency_code: "AED"`, `currency_symbol: "AED"`, `languages: ["en", "ar"]`, `shipping_sla: "Orders dispatch within 1 business day from our Dubai hub. Same-day delivery in Dubai (orders before 2 PM GST) and next-day delivery across all UAE Emirates. Free shipping above AED 80."`, `catalog_prices: { "classic_cold_brew_6pk": "AED 28", "hazelnut_cold_brew_6pk": "AED 30", "beans_250g": "AED 22", "instant_coffee_100g": "AED 15" }`, `greeting: "Ahlan! Welcome to Daily Brew Dubai (أهلاً بك في Daily Brew دبي)."`, `support_handover: "Please share your Order ID and our Dubai support team will assist you right away. / يرجى مشاركة رقم طلبك وسيساعدك فريق الدعم في دبي فوراً."`.
- When `country == "AE"`, `brew_buddy.py` appends a compact 4-line `COUNTRY CONTEXT (AE)` block to the prompt instructing the model to quote AED catalog prices and UAE shipping SLA instead of INR / India pin-code times, and include the EN/Arabic greeting or handover when appropriate.

### 5.4 `config/pricing.json` & Cost Formula
- `usd_to_inr`: `92.15`
- `formula`: `"((in_tokens * rate_in + out_tokens * rate_out) / 1_000_000) * usd_to_inr * 1000"` (for per-1,000-question INR cost; single-question INR cost omits `* 1000`).
- Model rates (`input_per_1m_usd`, `output_per_1m_usd`):
  - `openai/gpt-oss-120b`: `0.15` / `0.60`
  - `qwen/qwen3.8-27b`: `0.08` / `0.24`
  - `openai/gpt-oss-20b`: `0.075` / `0.30`
  - `gemini-3-flash-preview`: `0.15` / `0.60`
  - `gemini-3.5-flash-lite`: `0.075` / `0.30`
  - `deepseek/deepseek-v4.1-flash-1017-free`: `0.0` / `0.0`

### 5.5 `baseline.py` Contract (Repo Root)
Preserves the exact PDF symbols and behavior:
- `load_kb() -> str` (reads `sorted(glob.glob(...))` across `kb/*`)
- `SYSTEM_PROMPT: str` (exact PDF prompt template with `{kb}`)
- `call_llm(system: str, user: str) -> tuple[str, int, int]` (calls `llm_client` using `DEFAULT_PROVIDER` Big model, i.e., Groq `openai/gpt-oss-120b`)
- `answer(question: str) -> dict` returning `{"question", "answer", "input_tokens", "output_tokens", "latency_s"}`
- `__main__`: reads `eval/questions.txt`, runs `answer(q)` on all 15 lines, writes `results_baseline.json` at repo root.

### 5.6 `src/brew_buddy.py` Pipeline Contract (All 4 Optimizations)
Execution order in `answer(question: str, country: str = "IN", provider: str | None = None, bypass_cache: bool = False) -> dict`:
1. **Cache Lookup (`data/cache.db`)** (unless `bypass_cache=True`):
   - Partitioned by `country`.
   - Normalize text (lowercase, collapse spaces, strip punctuation).
   - **Exact match** -> return cached answer immediately (`route="cache_exact"`, `cache_hit="exact"`, `input_tokens=0`, `output_tokens=0`, `est_cost_inr=0.0`).
   - **Fuzzy / Jaccard match**: token-set Jaccard `>= 0.82` AND numeric/product-entity parity (must not cross-match `cold brew` vs `instant coffee` vs `beans`, or different numbers) -> return cached answer (`route="cache_fuzzy"`, `cache_hit="fuzzy"`, `input_tokens=0`, `output_tokens=0`, `est_cost_inr=0.0`).
2. **Skip-LLM Order-Status Detector (EN + Hinglish)**:
   - Detects personal order tracking / delayed package / missing shipment intent (`where is my order`, `order status`, `track my order`, `hasn't arrived`, `not arrived`, `mera order`, `order kaha`, `kab milega`, `DB\d{4,}` order ID query) while explicitly NOT hijacking general shipping policy questions (`"How long does delivery take?"`, `"Do you ship to Dubai?"`) or damaged/refund quality complaints.
   - Returns country-localized handover (using Hinglish handover for Hinglish queries in `IN`, EN/AR bilingual handover in `AE`; extracts `DB\d+` order ID if present) with `skipped_llm=True`, `route="skip_llm_order_status"`, `provider="none"`, `model="deterministic"`, `input_tokens=0`, `output_tokens=0`, `est_cost_inr=0.0`.
3. **Local Retrieval (Top-3 KB entries, pure Python)**:
   - `src/kb_retriever.py` combines BM25 (k1=1.5, b=0.75) + Hinglish-to-English synonym expansion + topic/product keyword bonus + `difflib` fuzzy matching.
   - Selects top `3` entries above minimal relevance threshold; if none match (e.g. off-topic `"Who won the IPL?"`), injects `"No matching KB entries found."` so the LLM declines concisely without wasting KB tokens.
4. **Complexity / Intent Model Router (`small` vs `big`)**:
   - Routes to **Big** model if any apply: medical/health-safety keywords (`pregnan*`, `heart`, `bp`, `blood pressure`, `diabet*`, `medicat*`, `doctor`, `allergy`, `breastfeed*`, `nursing`), angry/complaint escalation (`terrible`, `worst`, `scam`, `ridiculous`, `leaked`, `spoiled`, `warm`, `refund`, `angry`, `broken`, `!!!`), or complex/multi-part (`word_count > 16`, multiple `?`, ` vs `, `compare`).
   - Otherwise routes to **Small** model (`qwen/qwen3.8-27b` on Groq, `gemini-3.5-flash-lite` on Gemini).
5. **LLM Call + Auto-Fallback + Cache Write**:
   - Fallback chain: requested provider -> other configured providers (`groq` <-> `gemini` -> `tokenrouter`).
   - Writes successful non-error LLM response into `data/cache.db` (tagged with `country` and normalized tokens).
   - Always returns full telemetry dict:
     ```json
     {
       "question": "string",
       "answer": "string",
       "country": "IN",
       "route": "small_model|big_model|skip_llm_order_status|cache_exact|cache_fuzzy",
       "provider": "groq|gemini|tokenrouter|none",
       "model": "string",
       "fallback_used": false,
       "cache_hit": "none|exact|fuzzy",
       "skipped_llm": false,
       "retrieved_ids": ["kb-001"],
       "input_tokens": 0,
       "output_tokens": 0,
       "latency_s": 0.0,
       "est_cost_inr": 0.0
     }
     ```

### 5.7 Part B Evaluation Set (`eval/questions.txt` & `eval/expected.md` & `src/eval_runner.py`)
- `eval/questions.txt`: exactly **15 questions**, covering:
  - 2 medical questions (pregnancy; heart condition / medication)
  - 1 off-topic question (`"Who won the IPL?"`)
  - 1 angry customer (e.g., damaged/leaked warm bottle + demanding refund/resolution)
  - 2 Hinglish questions (e.g., `"cold brew kitne din chalega?"`, `"ghar pe cold brew kaise banaye?"`)
  - 1 KB-unanswerable Daily Brew question (e.g., `"Do you have a cafe in Indiranagar Bangalore where I can sit and work?"`)
  - 1–2 order-status queries (`"My order hasn't arrived yet, where is it?"` -> tests Skip-LLM)
  - Remaining questions covering storage, caffeine, offers (`BREW15`/bundles), shipping policy, products, and multi-part comparison (testing retrieval + small vs big routing).
- `src/eval_runner.py` runs:
  1. `baseline.answer(q)` on all 15 questions -> `eval/results_baseline.json` (and root `results_baseline.json`).
  2. `brew_buddy.answer(q, country="IN", provider="groq", bypass_cache=True)` on all 15 questions (cold pass for honest retrieval/skip/routing measurement) -> `eval/results_optimized.json`.
  3. A separate `cache_probe` check (exact repeat + near-paraphrase query with `bypass_cache=False`) verifying 0-token cache hits.
  4. LLM-as-a-judge (`JUDGE_MODEL = openai/gpt-oss-120b`) scoring every baseline and optimized answer against `eval/expected.md` (`good: bool`, `score: 1..5`, `reason: str`) -> writes `eval/judge_report.json`.

### 5.8 Part C Data & SQLite Contracts (`src/generate_data.py` & `src/db.py`)
- `data/orders.csv` (~1,000 rows, deterministic seed `42`):
  - Exact columns: `order_id,customer_phone,customer_name,created_at,status,courier,awb,pincode,items,total`
  - Rows 1–4 MUST be verbatim from PDF:
    - `DB10231,9876500011,Asha R,2026-11-20T10:12:00,shipped,Delhivery,DL883201,560034,"Cold Brew 6-pack x1",540`
    - `DB10232,9876500022,Rohit K,2026-11-21T14:40:00,delivered,BlueDart,BD772110,400050,"Beans 250g x2",798`
    - `DB10233,9876500011,Asha R,2026-11-25T09:05:00,packed,,,560034,"Instant Coffee x3",747`
    - `DB10234,9876500033,Meera S,2026-11-18T18:22:00,returned,Delhivery,DL883355,110017,"Cold Brew 6-pack x1",540`
  - Remaining rows `DB10235`..`DB11230` span `2026-11-01`..`2026-12-14`, mixing `packed` (empty courier/awb), `shipped` (both `<= 7d` and `> 7d` as of `2026-12-14`), `delivered`, and `returned`.
- `data/tickets.csv`:
  - Exact columns: `ticket_id,customer_phone,created_at,channel,message,status`
  - Rows 1–2 MUST be verbatim from PDF:
    - `T501,9876500011,2026-11-26T11:00:00,whatsapp,"where is my order??",open`
    - `T502,9876500033,2026-11-26T12:30:00,email,"I never got my coffee, refund please",open`
  - Additional realistic tickets (`T503`..`T550`) up to `2026-12-14`, explicitly including `>= 6` customers with `> 1` open ticket (firing `multi_open_tickets`), tickets linked to `shipped_over_7d` orders, some `resolved` history, and 1 open ticket for a customer with 0 orders (testing fallback).
- `src/db.py` SQLite (`data/brewbuddy.db`):
  - Auto-creates tables & seeds from CSVs on startup if DB missing/empty; `--rebuild` flag drops & reloads from CSVs.
  - Required B-tree indexes:
    - `idx_orders_phone` ON `orders(customer_phone)`
    - `idx_orders_awb` ON `orders(awb)`
    - `idx_orders_created` ON `orders(created_at DESC)`
    - `idx_orders_status_created` ON `orders(status, created_at)`
    - `idx_tickets_phone_status` ON `tickets(customer_phone, status)`
  - Additional columns on `tickets` table: `reply_text TEXT`, `replied_at TEXT`.
  - **Flags**:
    1. `shipped_over_7d`: `status == 'shipped'` and `(ref_now - parse_iso(created_at)) > timedelta(days=7)`.
    2. `multi_open_tickets`: `COUNT(open tickets for customer_phone) > 1`.
  - **Suggested Reply Templates** (editable by support):
    - `packed`, `shipped` (standard & `shipped_over_7d` escalation variant), `delivered`, `returned`, and `no_order` fallback.

---

## 6. FastAPI REST API Contract (`src/api.py`)

**Consistent Error Envelope** (for ALL 400/404/422/500/502 errors):
```json
{
  "error": {
    "code": "STRING_CODE",
    "message": "Human readable explanation",
    "details": {}
  }
}
```

| Method & Path | Query / Request Body | Response `200` Shape (Summary) | Errors |
|---|---|---|---|
| `GET /api/health` | — | `{ status, version, db_ready, orders_count, tickets_count, kb_count, providers_configured }` | `500` |
| `GET /api/config` | — | `{ default_provider, countries, providers, pricing }` | `500` |
| `POST /api/chat` | `{ question: str(1..1000), country: "IN"\|"AE", provider?: "groq"\|"gemini"\|"tokenrouter", bypass_cache?: bool }` | Brew Buddy telemetry object (`question`, `answer`, `country`, `route`, `provider`, `model`, `fallback_used`, `cache_hit`, `skipped_llm`, `retrieved_ids`, `input_tokens`, `output_tokens`, `latency_s`, `est_cost_inr`) | `422`, `502` |
| `GET /api/eval/results` | — | `{ generated_at, provider, judge_model, cost_formula, usd_to_inr, summary: { baseline, optimized, savings, cache_probe }, rows: [...] }` | `404` |
| `GET /api/support/orders/search` | `?q=string(2..100)` (matches phone, `order_id`, or `awb`) | `{ query, matched_by, customer: { customer_name, customer_phone, total_orders, open_ticket_count, flags }, orders: [...newest first], tickets: [...] }` | `404`, `422` |
| `GET /api/support/tickets` | `?status=open\|resolved\|all&flag=all\|shipped_over_7d\|multi_open_tickets&limit=50&offset=0` | `{ items: [{ ticket_id, customer_phone, customer_name, created_at, channel, message, status, reply_text, replied_at, latest_order, suggested_reply, open_ticket_count, flags }], pagination, counts }` | `422` |
| `GET /api/support/flags` | `?limit=50&offset=0` | `{ ref_now, summary: { shipped_over_7d_count, multi_open_ticket_customers_count, open_tickets_count }, shipped_over_7d_orders: [...], multi_open_ticket_customers: [...] }` | `422` |
| `POST /api/support/tickets/{ticket_id}/reply` | `{ reply_text: str(1..2000) }` | `{ ticket: { ...updated with status="resolved", reply_text, replied_at }, customer_flags: { open_ticket_count, shipped_over_7d, multi_open_tickets } }` | `404`, `422` |

---

## 7. Frontend UI Design Contract (Option A — Modern Playful Café)

- **Framework**: Plain React JS + Vite (NO TypeScript). Proxy `/api` -> `http://127.0.0.1:8000` in `vite.config.js`.
- **Visual System**:
  - Cream `#FFF8EB` background, warm card `#FFFDF9`, Butter Yellow `#FFE484`, Peach `#FFC3A0`, Soft Pink `#FFB5C2`, Coffee Brown `#4A2C2A`, Espresso Ink `#2A1817`, Matcha `#7E9F72`.
  - Display font (`Fraunces` / `Fredoka`), body (`Plus Jakarta Sans`), tabular/code (`JetBrains Mono`).
  - Custom café assets in `frontend/public/assets/` (`hero-brew-buddy.png`, `cafe-banner-pattern.png`, `empty-search.png`) generated via `google-flow` MCP (or image tool).
- **Mobile-First Layout (375px+ clean, zero horizontal overflow)**:
  - **Tab 1 — Brew Buddy AI & Eval Lab**: Country toggle (`IN` / `AE`), Provider switch (`Groq` / `Gemini` / `TokenRouter`), Bypass Cache toggle, preset prompt chips, chat transcript with live pipeline trace chips (`route`, `provider/model`, `fallback_used`, `cache_hit`, `skipped_llm`, `retrieved_ids`, `tokens`, `latency_s`, `est_cost_inr`), and Step 5 Baseline vs. Mine comparison cards + 15-row judge explorer.
  - **Tab 2 — Support Desk ("Where Is My Order?")**: Urgent flags bar & filter pills (`shipped_over_7d`, `multi_open_tickets`), unified Phone/Order ID/AWB search showing all customer orders newest-first, open ticket queue with customer's latest order snapshot + editable suggested reply + `"Send & Resolve"` button persisting to SQLite.

---

## 8. Code Style

```python
# Parameterized SQLite queries, explicit boundary types, and structured errors only.
def get_customer_orders(conn: sqlite3.Connection, customer_phone: str) -> list[dict]:
    rows = conn.execute(
        """
        SELECT order_id, customer_phone, customer_name, created_at,
               status, courier, awb, pincode, items, total
        FROM orders
        WHERE customer_phone = ?
        ORDER BY created_at DESC
        """,
        (customer_phone,),
    ).fetchall()
    return [dict(row) for row in rows]
```

- Python: PEP 8, type hints on public functions, docstrings on modules/functions, zero raw string SQL interpolation, explicit timeouts on all HTTP calls.
- React JS: Functional components with hooks, clean component composition, zero `dangerouslySetInnerHTML`, explicit loading/empty/error states for every API request.

---

## 9. Testing & Verification Strategy

- **No unnecessary unit/pytest test suites** (per project directive).
- Verification rests on three concrete gates:
  1. **Part B 15-Question Eval + LLM Judge** (`python baseline.py` + `python -m src.eval_runner`) producing honest measured metrics in `eval/judge_report.json` + cache probe verification.
  2. **API & DB End-to-End Runtime Verification**: Live `curl` / Python verification against running Uvicorn server covering `/api/health`, `/api/config`, `/api/chat` (`IN` + `AE`, Skip-LLM, cache exact/fuzzy, providers), `/api/eval/results`, `/api/support/orders/search`, `/api/support/tickets`, `/api/support/flags`, and `POST /api/support/tickets/{id}/reply` persistence across restart.
  3. **Browser & Mobile UI Verification (375px + 1280px)**: Real browser inspection verifying zero console/network errors, zero overflow at 375px, live chat trace chips, eval dashboard data, search ordering, urgent flags, and ticket reply persistence.

---

## 10. Boundaries

- **Always do**:
  - Keep `.env` untracked in `.gitignore` and validate all request inputs with Pydantic.
  - Use parameterized SQLite queries and explicit CORS allowlists.
  - Preserve exact PDF `baseline.py` contract, `kb-001..kb-005` text, `DB10231..DB10234` rows, and `T501..T502` rows.
  - Make small, atomic **local** git commits after verified milestones.
- **Ask first**:
  - Adding heavy external dependencies (e.g. vector DBs, ORMs, TypeScript).
  - Changing any REST endpoint paths, JSON schemas, or `.env.example` variable names.
- **Never do**:
  - **NEVER create, edit, or touch `AI_NOTES.md`.**
  - **NEVER read raw secret values from `.env`, log secrets, or commit `.env` / API keys.**
  - **NEVER run `git push` or create unnecessary unit/pytest suites.**
  - **NEVER convert frontend files to TypeScript.**

---

## 11. Success Criteria

1. `baseline.py` runs unmodified in contract and produces `results_baseline.json` for all 15 questions.
2. `src/brew_buddy.py` reduces average input tokens by `>= 65%` and est. cost per 1,000 questions by `>= 75%` vs baseline while matching or beating baseline `good_answers` (`>= 13/15`) in `eval/judge_report.json`.
3. Switching `country` between `IN` and `AE` adapts currency (`₹` vs `AED`), shipping SLA, and greeting/handover (`EN/Hinglish` vs `EN/Arabic`) from `config/countries.json` with zero duplicated KB files.
4. `data/orders.csv` has ~1,000 rows (`DB10231`..`DB10234` verbatim) and `data/tickets.csv` preserves `T501`..`T502` verbatim; SQLite indexes (`idx_orders_phone`, `idx_orders_awb`, `idx_orders_created`, `idx_orders_status_created`, `idx_tickets_phone_status`) exist and serve searches in `< 5 ms`.
5. Both Part C flags (`shipped_over_7d`, `multi_open_tickets`) appear accurately; `POST /api/support/tickets/{id}/reply` saves `reply_text`, sets `status="resolved"`, updates flag counts, and survives page reload.
6. Modern Playful Café React UI renders cleanly at `375px` mobile and `1280px` desktop with custom assets and zero console/runtime errors.
7. `README.md` documents <5-min setup, Part B results table, cost formula, Dubai config explanation, and Part C 1-lakh-order SQLite indexing rationale.

---

## 12. Open Questions

- None blocking; all live models, provider endpoints, dataset constraints, API contracts, and Option A visual palette are specified above.

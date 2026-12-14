# AGENTS.md — Daily Brew Repository Guide

> Operating rules and verified map for AI coding agents working in `/Users/yuvraj/Desktop/brewbuddy`.

## 1. Repository Map

- `baseline.py` — Naive Part B starter contract (`load_kb`, `SYSTEM_PROMPT`, `call_llm`, `answer`, `__main__` -> `results_baseline.json` + `eval/results_baseline.json`).
- `src/` — Backend Python 3.13 package:
  - `src/config_loader.py` — `.env` loader (`python-dotenv`), `config/countries.json`, `config/pricing.json`, public non-secret config.
  - `src/llm_client.py` — Multi-provider HTTP client (`groq`, `gemini`, `tokenrouter`) with 1x retry, cross-provider fallback, `<think>` stripping, and INR cost calculation.
  - `src/kb_retriever.py` — Pure-Python BM25 (`k1=1.5, b=0.75`) + Hinglish synonym + topic bonus + `difflib` fuzzy top-3 retriever.
  - `src/brew_buddy.py` — 4-stage pipeline: SQLite cache (`data/cache.db`) -> Skip-LLM order detector -> top-3 KB retrieval -> small/big model router -> country prompt overlay.
  - `src/eval_runner.py` — Runs 15-question `baseline.py` vs. `src.brew_buddy` cold pass + isolated `cache_probe` + LLM-as-a-judge -> `eval/judge_report.json`.
  - `src/generate_data.py` — Deterministic (`SEED = 42`) generator for `data/orders.csv` (1,000 rows) and `data/tickets.csv` (50 rows).
  - `src/db.py` — SQLite (`data/brewbuddy.db`) schema, 6 B-tree indexes, parameterized search (`phone` / `order_id` / `awb`), flags (`shipped_over_7d`, `multi_open_tickets`), suggested reply templates, and ticket resolution persistence.
  - `src/api.py` — FastAPI REST API (`/api/health`, `/api/config`, `/api/chat`, `/api/eval/results`, `/api/support/*`), Pydantic validation, security headers, CORS allowlist, and optional `frontend/dist/` serving.
- `config/` — `countries.json` (`IN` and `AE` overlays) and `pricing.json` (`usd_to_inr: 92.15`, USD/1M model rates, cost formula).
- `kb/` — Exactly 20 knowledge base text files (`kb-001.txt`..`kb-020.txt`). Keep no extra files here (`baseline.py` globs `kb/*`).
- `data/` — Tracked CSV fixtures (`orders.csv`, `tickets.csv`) and gitignored runtime SQLite DBs (`brewbuddy.db`, `cache.db`).
- `eval/` — `questions.txt` (15 questions), `expected.md` (15 rubrics), `results_baseline.json`, `results_optimized.json`, `judge_report.json`.
- `frontend/` — Plain-JS React 18 + Vite 6 Modern Playful Café UI:
  - `frontend/vite.config.js` — Proxies `/api` to `http://127.0.0.1:8000`.
  - `frontend/public/assets/` — `hero-brew-buddy.jpg`, `brew-buddy-mascot.jpg`, `support-parcel-cafe.jpg`.
  - `frontend/src/api/client.js`, `frontend/src/utils/format.js`, `frontend/src/styles/{tokens,global}.css`, `frontend/src/components/{Header,BrewBuddyTab,EvalPanel,SupportDeskTab,Icons}.jsx`.
- `tasks/` — `SPEC.md`, `plan.md`, `todo.md`.
- `.env.example`, `.gitignore`, `requirements.txt`, `README.md`.

## 2. Verified Commands

Run backend commands from the repository root (`/Users/yuvraj/Desktop/brewbuddy`):

```bash
# Optional fresh virtualenv setup (dependencies from requirements.txt)
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Generate deterministic CSV fixtures & rebuild SQLite DB (orders=1000, tickets=50)
python3 -m src.generate_data
python3 -m src.db --rebuild

# Run Part B baseline & full 15-question benchmark + LLM judge
python3 baseline.py
python3 -m src.eval_runner
# Or refresh only summary.cache_probe in eval/judge_report.json:
python3 -m src.eval_runner --refresh-cache-probe

# Start FastAPI backend (port 8000)
python3 -m uvicorn src.api:app --reload --host 127.0.0.1 --port 8000
```

Run frontend commands from `frontend/`:

```bash
cd frontend
npm install
npm run dev -- --host 127.0.0.1 --port 5173
npm run build
```

- Verified in this repo checkout: `python3 -m src.db --rebuild` (rebuilt 1,000 orders, 50 tickets, 40 open, 6 indexes), `cd frontend && npm run build` (built `frontend/dist/` in 363ms), and `cd frontend && npm audit --omit=dev` (0 vulnerabilities).
- Note on reference date: `src/generate_data.py` generates dates relative to `REF_NOW = 2026-12-14T15:00:00`. Set `BREW_REF_NOW=2026-12-14T15:00:00Z` if running deterministic Part C flag demos after December 2026.

## 3. Tech Stack & Architectural Conventions

- **Backend**: Python 3.13 (`fastapi==0.142.2`, `uvicorn==0.54.0`, `pydantic==2.13.5`, `httpx==0.28.1`, `python-dotenv==1.2.4`, stdlib `sqlite3`). Keep retrieval/caching pure Python (no external vector DBs or ORMs).
- **Frontend**: Plain JavaScript React (`.jsx`/`.js`) + Vite + vanilla CSS (`tokens.css`, `global.css`). **Never introduce TypeScript (`.ts`/`.tsx`).**
- **API Contract**: Keep all 8 routes under `/api/*` and always return `{ "error": { "code", "message", "details" } }` for error responses. Use Pydantic `ConfigDict(extra="forbid")` on request models.
- **SQLite Discipline**: Use parameterized `?` queries everywhere (`src/db.py` and `src/brew_buddy.py`). Never interpolate user input into SQL strings. Preserve all 6 B-tree indexes (`idx_orders_phone`, `idx_orders_awb`, `idx_orders_created`, `idx_orders_status_created`, `idx_orders_status_shipped`, `idx_tickets_phone_status`).

## 4. Hard Boundaries (Do Not Violate)

- **Never create, edit, or touch `AI_NOTES.md`.** It is reserved exclusively for the human author.
- **Never read, log, print, or commit `.env` or any API key.** `.env` is gitignored; document environment variables only via `.env.example`.
- **Never run `git push`** without explicit user instruction.
- **Never break verbatim starter contracts**:
  - `baseline.py`: keep `load_kb()`, `SYSTEM_PROMPT`, `call_llm(system, user)`, `answer(question)`, and `__main__` intact.
  - `kb/kb-001.txt`..`kb-005.txt`: keep original text verbatim.
  - `data/orders.csv` (`DB10231`..`DB10234`) and `data/tickets.csv` (`T501`..`T502`): keep sample rows verbatim at the top of the CSVs.
- **No pytest / test-suite bloat**: validate edits with `python3 -m src.db --rebuild`, `cd frontend && npm run build`, targeted API/eval runs, and real browser checks (`375px` mobile + `1440px` desktop) rather than adding large unit-test frameworks.

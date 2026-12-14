# Task Checklist: Daily Brew (Part B + Part C)

> Execute in dependency order. Respect boundaries: NEVER commit `.env` or secrets, NEVER touch/create `AI_NOTES.md`, NEVER use TypeScript in `frontend/`, and do NOT write unnecessary pytest/unit test suites.

---

## Task 1: Repo Hygiene, `.gitignore`, `.env.example`, `requirements.txt`, and `AGENTS.md`

**Description:** Establish repository safety boundaries, dependency manifest, environment template, and root AI instructions (`AGENTS.md`) before writing application code or making commits.
**Acceptance criteria:**
- [ ] `.gitignore` ignores `.env`, `.env.*` (with `!.env.example`), `.venv/`, `__pycache__/`, `data/*.db*`, `frontend/node_modules/`, `frontend/dist/`.
- [ ] `.env.example` contains all 11 required environment keys with safe placeholder values (zero real secrets).
- [ ] `requirements.txt` pins `fastapi`, `uvicorn[standard]`, `pydantic`, `httpx`, `python-dotenv`.
- [ ] `AGENTS.md` documents tech stack, exact run commands, conventions, API contract reference, and hard boundaries (`AI_NOTES.md` untouched, `.env` never read/committed, no TypeScript, no `git push`).
**Verification:**
- [ ] `git status --short` shows `.env` is ignored (no longer listed as untracked).
- [ ] `cat .env.example` matches `tasks/SPEC.md` §5.1 verbatim.
**Dependencies:** None
**Files likely touched:** `.gitignore`, `.env.example`, `requirements.txt`, `AGENTS.md`
**Estimated scope:** Small (4 files)

---

## Task 2: Author Knowledge Base (`kb-001`..`kb-020`) and Country/Pricing Configs

**Description:** Create the 20 Daily Brew KB files preserving `kb-001`..`kb-005` verbatim from the PDF plus 15 domain entries across all 7 topics, and create `config/countries.json` (`IN`, `AE`) and `config/pricing.json`.
**Acceptance criteria:**
- [ ] `kb/kb-001.txt`..`kb/kb-020.txt` exist (and no other files exist inside `kb/`).
- [ ] `kb-001`..`kb-005` match PDF wording; `kb-006`..`kb-020` cover `brewing`, `storage`, `caffeine`, `products`, `offers`, `orders`, `health-safety` with INR prices consistent with `orders.csv`.
- [ ] `config/countries.json` defines `IN` and `AE` overlays (currency, catalog prices, shipping SLA, greetings, support handover).
- [ ] `config/pricing.json` defines `usd_to_inr: 92.15`, the exact formula, and USD/1M token rates for all Groq, Gemini, and TokenRouter models.
**Verification:**
- [ ] `python3 -c 'import glob, json; assert len(glob.glob("kb/kb-*.txt")) == 20; json.load(open("config/countries.json")); json.load(open("config/pricing.json")); print("OK")'`
**Dependencies:** Task 1
**Files likely touched:** `kb/kb-001.txt`..`kb/kb-020.txt`, `config/countries.json`, `config/pricing.json`
**Estimated scope:** Medium (config + KB entries; single logical batch)

---

### Checkpoint 1: Foundation Gate
- [ ] `.venv` created and `pip install -r requirements.txt` succeeds
- [ ] `.env` confirmed ignored by `git status`
- [ ] Atomic local commit: `chore: initialize repo config, kb entries, and agent rules`

---

## Task 3: Config Loader, Multi-Provider LLM Gateway (`src/llm_client.py`), and `baseline.py`

**Description:** Implement centralized config loading, the unified Groq/Gemini/TokenRouter HTTP client with auto-fallback and INR cost calculation, and the root `baseline.py` preserving the exact PDF starter contract.
**Acceptance criteria:**
- [ ] `src/config_loader.py` loads `.env` via `python-dotenv`, `config/countries.json`, and `config/pricing.json` cleanly without leaking secrets.
- [ ] `src/llm_client.py` calls Groq (`openai/gpt-oss-120b`, `qwen/qwen3.8-27b`, `openai/gpt-oss-20b`), Gemini (`gemini-3-flash-preview`, `gemini-3.5-flash-lite`), and TokenRouter (`deepseek/deepseek-v4.1-flash-1017-free`), strips `<think>` tags cleanly, returns exact provider token counts + `fallback_used`, and calculates INR cost using `config/pricing.json`.
- [ ] `baseline.py` at repo root exposes exact `load_kb()`, `SYSTEM_PROMPT`, `call_llm(system, user)`, `answer(question)`, and `__main__` writing `results_baseline.json`.
**Verification:**
- [ ] `python3 -c 'import baseline; kb=baseline.load_kb(); assert "kb-001" in kb and "kb-020" in kb; r=baseline.answer("How do I make cold brew at home?"); assert all(k in r for k in ("question","answer","input_tokens","output_tokens","latency_s")); print(r)'`
**Dependencies:** Task 2
**Files likely touched:** `src/__init__.py`, `src/config_loader.py`, `src/llm_client.py`, `baseline.py`
**Estimated scope:** Medium (4 files)

---

## Task 4: Local KB Retriever (`src/kb_retriever.py`) and Optimized Brew Buddy (`src/brew_buddy.py`)

**Description:** Implement pure-Python BM25+keyword+Hinglish+fuzzy top-3 retrieval and the 4-stage `src/brew_buddy.py` pipeline (Persistent Exact/Fuzzy SQLite Cache -> Skip-LLM Order Detector -> Top-3 Retrieval + Country Overlay -> Small/Big Model Router).
**Acceptance criteria:**
- [ ] `src/kb_retriever.py` parses all 20 KB files and returns top-3 ranked entries with Hinglish synonym support and minimal-relevance threshold.
- [ ] `src/brew_buddy.py` uses `data/cache.db` partitioned by `country` for exact + entity/number-guarded fuzzy (`>= 0.82` Jaccard) hits (`bypass_cache` honored).
- [ ] Skip-LLM intercepts personal order-status queries (EN + Hinglish) without intercepting general shipping-policy questions, returning localized `IN`/`AE` handover with 0 tokens.
- [ ] Router picks `small` vs `big` model appropriately and returns the full telemetry dictionary specified in `tasks/SPEC.md` §5.6.
**Verification:**
- [ ] Run quick Python verification covering 4 queries: storage (small), pregnancy (big), `"where is my order DB10231?"` (skip-LLM), and repeated/paraphrased query (exact & fuzzy cache hits), plus `country="AE"` (AED + Arabic handover).
**Dependencies:** Task 3
**Files likely touched:** `src/kb_retriever.py`, `src/brew_buddy.py`
**Estimated scope:** Small (2 files)

---

## Task 5: Part C Dataset Generator (`src/generate_data.py` -> `orders.csv` & `tickets.csv`) *(Parallelizable with Tasks 3–4)*

**Description:** Write a deterministic generator script producing ~1,000 rows in `data/orders.csv` and ~45–50 rows in `data/tickets.csv`, keeping PDF sample rows `DB10231`..`DB10234` and `T501`..`T502` verbatim at the top and ensuring realistic test cases for both urgent flags.
**Acceptance criteria:**
- [ ] `data/orders.csv` has 1,000 data rows (`DB10231`..`DB11230`), with rows 1–4 matching PDF verbatim (including empty courier/awb for `DB10233` `packed`).
- [ ] `data/tickets.csv` starts with `T501`..`T502` verbatim and adds realistic tickets up to `2026-12-14`, including `>= 6` customers with `> 1` open ticket (`multi_open_tickets`), tickets linked to `shipped_over_7d` orders, some `resolved` tickets, and 1 open ticket for a customer with 0 orders.
**Verification:**
- [ ] `python -m src.generate_data` succeeds and prints row counts + flag preview counts; `head -n 5 data/orders.csv` and `head -n 3 data/tickets.csv` match PDF verbatim.
**Dependencies:** Task 1
**Files likely touched:** `src/generate_data.py`, `data/orders.csv`, `data/tickets.csv`
**Estimated scope:** Small (3 files)

---

## Task 6: Part C SQLite Layer (`src/db.py` — Schema, Indexes, Search, Flags, Reply Persistence)

**Description:** Implement `src/db.py` to initialize/auto-seed `data/brewbuddy.db`, create all 5 required B-tree indexes, execute parameterized searches (phone/order ID/AWB returning all customer orders newest-first), compute `shipped_over_7d` and `multi_open_tickets`, generate status-based editable suggested replies, and persist ticket resolutions.
**Acceptance criteria:**
- [ ] Creates `orders` and `tickets` tables plus `idx_orders_phone`, `idx_orders_awb`, `idx_orders_created`, `idx_orders_status_created`, `idx_tickets_phone_status`.
- [ ] Search by `DB10231`, `9876500011`, or `DL883201` resolves Asha R and returns `DB10233` (`2026-11-25`) before `DB10231` (`2026-11-20`).
- [ ] All 5 suggested-reply templates (`packed`, `shipped` standard + delayed, `delivered`, `returned`, `no_order`) populate cleanly.
- [ ] `resolve_ticket(ticket_id, reply_text)` updates `status='resolved'`, `reply_text`, `replied_at` in SQLite atomically.
**Verification:**
- [ ] `python -m src.db --rebuild` creates `data/brewbuddy.db`; Python check confirms 1,000 orders, indexes present via `PRAGMA index_list`, both flags > 0, and reply update persists.
**Dependencies:** Task 5
**Files likely touched:** `src/db.py`
**Estimated scope:** Small (1 file)

---

### Checkpoint 2: Core Engines Gate
- [ ] All 4 Brew Buddy optimizations verified via live Groq probe (`IN` & `AE`)
- [ ] SQLite DB rebuilt cleanly from CSVs with all 5 B-tree indexes & flags firing
- [ ] Atomic local commit: `feat: implement brew buddy optimizations and sqlite support engine`

---

## Task 7: Author Evaluation Question Set (`eval/questions.txt` & `eval/expected.md`)

**Description:** Create the 15-question evaluation benchmark covering all PDF edge cases (2 medical, 1 off-topic, 1 angry customer, 2 Hinglish, 1 KB-unanswerable, plus order-status and domain questions) and one-line expected answer rubrics.
**Acceptance criteria:**
- [ ] `eval/questions.txt` contains exactly 15 non-empty questions satisfying every PDF requirement.
- [ ] `eval/expected.md` provides numbered 1..15 expectations matching each line of `eval/questions.txt`.
**Verification:**
- [ ] `wc -l eval/questions.txt` == 15; human/agent audit confirms all 5 tricky categories present.
**Dependencies:** Task 2
**Files likely touched:** `eval/questions.txt`, `eval/expected.md`
**Estimated scope:** Small (2 files)

---

## Task 8: Evaluation Runner & LLM-as-a-Judge (`src/eval_runner.py`)

**Description:** Implement `src/eval_runner.py` to benchmark `baseline.py` vs `src/brew_buddy.py` (`bypass_cache=True` cold pass + separate `cache_probe`) across all 15 questions, score quality with `JUDGE_MODEL` (`openai/gpt-oss-120b`), and emit `results_baseline.json`, `eval/results_baseline.json`, `eval/results_optimized.json`, and `eval/judge_report.json`.
**Acceptance criteria:**
- [ ] Executes live calls against Groq using `.env` keys (with fallback & pacing if rate-limited).
- [ ] Computes honest averages (`avg_input_tokens`, `avg_output_tokens`, `est_cost_per_1k_inr`, `avg_latency_s`, `good_answers`) using `config/pricing.json` formula.
- [ ] `eval/judge_report.json` matches the schema consumed by `GET /api/eval/results` and `EvalPanel.jsx`.
**Verification:**
- [ ] Run `python baseline.py` and `python -m src.eval_runner`; inspect `eval/judge_report.json` summary metrics to confirm token/cost reduction and `good_answers >= 13/15`.
**Dependencies:** Task 4, Task 7
**Files likely touched:** `src/eval_runner.py`, `results_baseline.json`, `eval/results_baseline.json`, `eval/results_optimized.json`, `eval/judge_report.json`
**Estimated scope:** Medium (5 files)

---

### Checkpoint 3: Benchmark Gate
- [ ] Real measured `eval/judge_report.json` committed with honest Baseline vs Mine numbers
- [ ] Atomic local commit: `feat: add 15-question eval set and llm judge benchmark results`

---

## Task 9: FastAPI REST API (`src/api.py`)

**Description:** Build the FastAPI server exposing all 8 contract endpoints, Pydantic request validation, consistent `{ "error": { "code", "message", "details" } }` exception handlers, CORS allowlist, security headers, DB auto-initialization on startup, and optional static frontend serving.
**Acceptance criteria:**
- [ ] Implements `GET /api/health`, `GET /api/config`, `POST /api/chat`, `GET /api/eval/results`, `GET /api/support/orders/search`, `GET /api/support/tickets`, `GET /api/support/flags`, `POST /api/support/tickets/{ticket_id}/reply`.
- [ ] Handles `RequestValidationError`, `HTTPException`, and unexpected exceptions in the exact `{ error }` envelope (zero stack traces).
- [ ] Enforces CORS allowlist (`localhost:5173`, `127.0.0.1:5173`, `localhost:8000`, `127.0.0.1:8000`) and security headers.
**Verification:**
- [ ] Start Uvicorn (`uvicorn src.api:app --port 8000`) and verify all 8 endpoints + 404/422 error shape via `curl`.
**Dependencies:** Task 6, Task 8
**Files likely touched:** `src/api.py`
**Estimated scope:** Small (1 file)

---

## Task 10: Custom Café Assets & Vite Plain-JS React Shell (`frontend/`) *(Parallelizable with Task 9)*

**Description:** Generate custom Modern Playful Café visual assets (`frontend/public/assets/`), scaffold the Vite plain-JS React app (NO TypeScript) with `/api` proxy, configure Google Fonts + warm pastel design tokens (`#FFF8EB`, `#FFE484`, `#FFC3A0`, `#FFB5C2`, `#4A2C2A`, `#2A1817`, `#7E9F72`), and build `Header.jsx`, `App.jsx`, and `api/client.js`.
**Acceptance criteria:**
- [ ] Zero `.ts`/`.tsx` files anywhere in `frontend/`.
- [ ] Assets `hero-brew-buddy.png`, `cafe-banner-pattern.png`, `empty-search.png` exist in `frontend/public/assets/`.
- [ ] `npm run dev` renders header + two-tab navigation cleanly at `375px` and `1280px` with zero console errors.
**Verification:**
- [ ] `cd frontend && npm install && npm run build` exits 0 with zero TypeScript dependencies.
**Dependencies:** Task 1
**Files likely touched:** `frontend/package.json`, `frontend/vite.config.js`, `frontend/index.html`, `frontend/src/main.jsx`, `frontend/src/App.jsx`, `frontend/src/styles/tokens.css`, `frontend/src/styles/global.css`, `frontend/src/api/client.js`, `frontend/src/components/Header.jsx`, `frontend/public/assets/*`
**Estimated scope:** Medium (scaffold + shared chrome; keep modular)

---

## Task 11: Brew Buddy AI Chat & Eval Lab UI (`BrewBuddyTab.jsx` & `EvalPanel.jsx`)

**Description:** Build Tab 1 with country (`IN`/`AE`), provider (`Groq`/`Gemini`/`TokenRouter`), and Bypass Cache controls, preset prompt chips, chat bubbles with live pipeline trace chips, and the Step 5 Baseline vs. Mine comparison cards + 15-question judge explorer.
**Acceptance criteria:**
- [ ] Live chat calls `POST /api/chat` and renders every telemetry chip (`route`, `provider/model`, `fallback_used`, `cache_hit`, `skipped_llm`, `retrieved_ids`, `tokens`, `latency_s`, `est_cost_inr`).
- [ ] `EvalPanel.jsx` loads `GET /api/eval/results`, displays Baseline vs. Mine metrics, `%` savings, transparent cost formula, cache probe proof, and expandable 15-row answer + judge comparison.
**Verification:**
- [ ] Test interactive queries in browser (`IN` Hinglish, `AE` price/delivery, Skip-LLM order status, repeat cache hit) and verify `EvalPanel` renders all 15 rows cleanly at `375px` and `1280px`.
**Dependencies:** Task 9, Task 10
**Files likely touched:** `frontend/src/components/BrewBuddyTab.jsx`, `frontend/src/components/EvalPanel.jsx`, `frontend/src/App.jsx`
**Estimated scope:** Small (3 files)

---

## Task 12: Support Desk UI (`SupportDeskTab.jsx`)

**Description:** Build Tab 2 ("Where Is My Order?") featuring urgent flags summary bar + filter pills (`shipped_over_7d`, `multi_open_tickets`), unified Phone/Order ID/AWB search displaying all customer orders newest-first, and the open ticket queue with latest order context, editable suggested reply, and `"Send & Resolve"` persistence.
**Acceptance criteria:**
- [ ] Search by `DB10231`, `9876500011`, or `DL883201` shows Asha R's orders newest-first (`DB10233` before `DB10231`) and highlights `shipped_over_7d`.
- [ ] Filter pills filter queue by `shipped_over_7d` and `multi_open_tickets`, and toggle `Open` vs `All`.
- [ ] Editing a suggested reply and clicking `"Send & Resolve"` calls `POST /api/support/tickets/{id}/reply`, updates ticket status to `resolved`, refreshes flag counts, and persists across browser reload.
**Verification:**
- [ ] Browser E2E test of search, filter flags, edit reply, resolve ticket, and page reload confirming persistence at both `375px` and `1280px`.
**Dependencies:** Task 9, Task 10
**Files likely touched:** `frontend/src/components/SupportDeskTab.jsx`, `frontend/src/App.jsx`
**Estimated scope:** Small (2 files)

---

### Checkpoint 4: Full-Stack Integration & Browser Gate
- [ ] `cd frontend && npm run build` succeeds
- [ ] Browser verification confirms zero console errors, zero 4xx/5xx on valid flows, clean `375px` mobile layout, and persistent SQLite ticket resolution
- [ ] Atomic local commit: `feat: add fastapi backend and modern playful cafe react ui`

---

## Task 13: Author `README.md` & Final Verification Pass

**Description:** Write the complete `README.md` covering <5-minute setup, Part B Baseline vs. Mine table (with exact numbers from `eval/judge_report.json`), cost formula, Dubai (`AE`) multi-country bonus explanation, Part C 1-lakh-order SQLite B-tree indexing explanation, and next-week roadmap. Perform final clean check.
**Acceptance criteria:**
- [ ] `README.md` includes exact benchmark numbers matching `eval/judge_report.json` verbatim.
- [ ] Explicitly answers PDF Q5 ("1 lakh orders" -> why naive CSV O(N) scan degrades and how SQLite B-tree indexes drop lookup to O(log N)).
- [ ] Repo clean: `.env` untracked, `AI_NOTES.md` NOT created/modified, frontend production build passes.
**Verification:**
- [ ] Fresh verify commands (`python -m src.db`, `uvicorn`, `npm run build`) and `git status` check.
**Dependencies:** Task 8, Task 11, Task 12
**Files likely touched:** `README.md`
**Estimated scope:** Small (1 file)

---

### Checkpoint 5: Delivery Ready
- [ ] All acceptance criteria met
- [ ] Atomic local commit: `docs: add README with setup, benchmark results, and scaling notes`
- [ ] Do NOT run `git push`

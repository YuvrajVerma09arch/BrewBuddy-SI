# Implementation Plan: Daily Brew (Part B + Part C)

## Overview

We will build Daily Brew vertically from shared repo foundations and contracts (`kb/*`, `config/*`, `AGENTS.md`), through the two parallel core engines (Part B Brew Buddy optimization + eval pipeline, and Part C SQLite data/search/flag engine), into the FastAPI REST server (`src/api.py`), and finally the Modern Playful Café React JS frontend (`frontend/`) plus `README.md` and end-to-end runtime/browser verification.

## Architecture Decisions

1. **Pure-Python BM25 + Hinglish/Fuzzy Retrieval over Vector DBs**: With 20 concise KB entries, a deterministic BM25 + Hinglish synonym map + `difflib` scorer executes in `< 1 ms` with zero embedding API cost, zero cold-start latency, and full inspectability via `retrieved_ids`.
2. **Single Shared KB + `config/countries.json` Overlay**: Instead of cloning `kb/*.txt` per region, `IN` and `AE` overlays inject local currency, catalog prices, shipping SLA, and bilingual handover instructions cleanly at runtime.
3. **SQLite (`data/brewbuddy.db` + `data/cache.db`) with B-tree Indexes**: Using stdlib `sqlite3` avoids external DB setup while providing ACID ticket resolution persistence, concurrent-safe caching, and `< 5 ms` O(log N) lookups scalable to 100k+ orders via the 5 defined B-tree indexes.
4. **Unified `httpx` Multi-Provider Gateway (`src/llm_client.py`)**: Direct REST calls to Groq, Gemini, and TokenRouter give exact token usage extraction (`prompt_tokens`/`completion_tokens`/`usageMetadata`), uniform `25s` timeouts, automatic fallback chains, and single-source-of-truth INR cost calculation shared by `baseline.py`, `brew_buddy.py`, and `eval_runner.py`.
5. **Cold Benchmark + Separate Cache Probe for Honest Numbers**: `eval_runner.py` evaluates the 15 distinct questions with `bypass_cache=True` so savings reflect true retrieval + Skip-LLM + model routing, and runs an explicit `cache_probe` to verify exact & fuzzy 0-token cache hits separately.
6. **Plain JS React + Vite (`frontend/`)**: Keeps UI iteration fast and clean with zero TypeScript overhead, modular CSS design tokens, and Vite proxy to FastAPI during dev (plus static dist fallback).

---

## Task List & Phased Execution

### Phase 1: Foundation & Contracts (`kb-data`)
- [ ] Task 1: Repo hygiene, `.gitignore`, `.env.example`, `requirements.txt`, and `AGENTS.md`
- [ ] Task 2: Author `kb/kb-001.txt`..`kb/kb-020.txt`, `config/countries.json`, and `config/pricing.json`
- [ ] **Checkpoint 1**: Verify `.env` is ignored by git, all 20 KB files parse cleanly, and commit foundation.

### Phase 2: Parallel Core Engines (`llm-gateway` + `brew-buddy-engine` ‖ `support-data`)
- [ ] Task 3: Build `src/config_loader.py`, `src/llm_client.py` (Groq/Gemini/TokenRouter + fallback + cost math), and `baseline.py`
- [ ] Task 4: Build `src/kb_retriever.py` (BM25 + keyword + Hinglish + fuzzy top-3) and `src/brew_buddy.py` (Cache + Skip-LLM + Retrieval + Model Router)
- [ ] Task 5: Build `src/generate_data.py` -> `data/orders.csv` (~1,000 rows) & `data/tickets.csv` (preserving sample rows verbatim) *(parallelizable with Tasks 3–4)*
- [ ] Task 6: Build `src/db.py` (SQLite schema, 5 B-tree indexes, customer order search, flag evaluation, suggested replies, reply resolution) *(parallelizable after Task 5)*
- [ ] **Checkpoint 2**: Smoke-test `baseline.py`, `brew_buddy.py` across all 4 routes (`cache`, `skip_llm`, `small_model`, `big_model`) + `IN`/`AE`, and verify SQLite row counts/indexes/flags.

### Phase 3: Evaluation Benchmark (`eval-benchmark`)
- [ ] Task 7: Author `eval/questions.txt` (15 questions) and `eval/expected.md`
- [ ] Task 8: Build & run `src/eval_runner.py` (Baseline vs Optimized + LLM-as-a-judge -> `results_baseline.json`, `eval/results_*.json`, `eval/judge_report.json`)
- [ ] **Checkpoint 3**: Inspect `eval/judge_report.json` to confirm honest savings (`>= 65%` input token drop, `>= 75%` cost drop) and high answer quality (`>= 13/15`).

### Phase 4: REST API & Frontend (`api-server` -> `cafe-ui`)
- [ ] Task 9: Build `src/api.py` (FastAPI endpoints, Pydantic validation, consistent `{ error }` envelope, CORS, security headers)
- [ ] Task 10: Generate custom café assets (`frontend/public/assets/`) and scaffold Vite + plain React JS shell + design tokens (`frontend/`) *(asset gen & Vite scaffold parallelizable with Task 9)*
- [ ] Task 11: Implement `BrewBuddyTab.jsx` & `EvalPanel.jsx` (country/provider toggles, pipeline trace chips, Step 5 dashboard)
- [ ] Task 12: Implement `SupportDeskTab.jsx` (unified search, urgent flags bar/filters, ticket queue with latest order + editable reply persistence)
- [ ] **Checkpoint 4**: Build frontend (`npm run build`), run live API + 375px/1280px browser verification across all interactive flows.

### Phase 5: Documentation & Final Verification
- [ ] Task 13: Write `README.md` (<5-min runbook, Part B table, cost formula, Dubai bonus, 1-lakh-orders SQLite index analysis) and run final clean verification pass
- [ ] **Checkpoint 5**: Final `git status` check (confirm `.env` untracked, `AI_NOTES.md` untouched/absent) and atomic local commit.

---

## Parallelization Opportunities

- **Track A (LLMOps / AI)**: Tasks 3 → 4 → 7 → 8
- **Track B (Data / Backend DB)**: Tasks 5 → 6
- **Track C (Frontend Assets & Shell)**: Task 10 scaffolding & `google-flow` assets can start right after `SPEC.md` is locked, then Tasks 11–12 wire into Task 9 (`src/api.py`).
- **Must be sequential**: Task 1 (`.gitignore` + config hygiene) before any git commit; Task 2 (`kb/*` + `config/*`) before Tasks 3–4; Task 5 before Task 6; Task 9 (`src/api.py`) before full browser E2E testing of Tasks 11–12.

---

## Risks and Mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| Live Groq/Gemini rate limits or transient 429/5xx during `eval_runner.py` | High | Built-in exponential retry (1x) + automatic provider fallback (`groq` -> `gemini` -> `tokenrouter`) and per-question pacing (`0.5s` delay if needed) in `eval_runner.py`. |
| Reasoning models (`gpt-oss-120b`, `qwen3.8-27b`) consuming `max_tokens` on internal thinking or emitting `<think>` tags | Medium | Set generous `max_tokens=1024`, parse & strip `<think>...</think>` cleanly for display while keeping true provider-reported `completion_tokens` for cost honesty. |
| Fuzzy cache false-positive matching across different products/numbers (`cold brew` vs `instant coffee`) | High | Require BOTH Jaccard similarity `>= 0.82` AND extracted product-entity + digit-token equality before returning a fuzzy cache hit, partitioned strictly by `country`. |
| Skip-LLM falsely triggering on general shipping policy questions (`"How many days for delivery?"`) | Medium | Match personal order tracking/delay cues (`my order`, `where is`, `arrived`, `track`, `DB\d+`, `kaha hai`) and exclude general policy phrasing (`how long does`, `delivery take`, `shipping fee`, `ship to`). |
| Accidental commit of `.env` or creation of `AI_NOTES.md` | Critical | Put `.gitignore` in Task 1 before any commit; explicitly forbid `AI_NOTES.md` in `AGENTS.md`, `SPEC.md`, and final verification checklist. |

---

## Open Questions

- None — ready for execution in phased order.

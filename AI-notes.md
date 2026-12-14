# AI Notes — How I Directed and Checked the AI Tools

Main build: Antigravity CLI (agy), one main session (raw log in `ai-logs/`),
followed by my own review pass with fixes. Below are the places the AI got
something wrong or sub-optimal, how I caught each one, and what I changed.

## 1. Wrong USD→INR conversion rate (₹85 used, ₹92.15 is correct)

The AI pinned `usd_to_inr: 85.0` in `config/pricing.json` and propagated it
everywhere — README results table, judge report, UI conversion label. I
caught it by checking the cost formula against the live rate: 1 USD = ₹92.15,
not ₹85, so every INR estimate was understated by ~8%.
Fix: `usd_to_inr` set to 92.15 as the single source in `config/pricing.json`
(with matching fallbacks in `llm_client.py`/`eval_runner.py`), and all ₹
figures recomputed from the stored token counts — baseline ₹27.20 vs mine
₹7.05 per 1,000 questions (was ₹25.09 / ₹6.51). Savings percentages unchanged.

## 2. Raw markdown (`**`) shown to users in the chat UI

LLM answers containing `**bold**` and `*` bullet lists were rendered as plain
text, so customers saw literal asterisks — I spotted this on a Dubai/AED
answer ("The **Classic Cold Brew 6-pack** is **AED 28**…").
Fix: added a small safe markdown-lite renderer (`MarkdownText.jsx`) —
paragraphs, bold, italic, bullet lists — using React text nodes only
(no `dangerouslySetInnerHTML`, no new dependency), wired into both the chat
bubbles and the Eval answer panes.

## 3. "Shipped > 7 days" flag measured from order date, not ship date

Reviewing `src/db.py`, I found the schema had no `shipped_at` at all, so the
overdue-shipped flag used `created_at` age. An order packed for a week and
shipped yesterday would false-flag as overdue, and suggested replies quoted
order age as shipping age.
Fix: derive `shipped_at` deterministically at seed/backfill time
(created_at + 0–2 days dispatch window, NULL while packed — the assignment
CSV schema has no ship-date column), index it
(`idx_orders_status_shipped`), and base flags, reply templates, and UI badges
("days since shipped") on dispatch age. Verified on both DB upgrade and
fresh-rebuild paths; overdue count is 78 at the 2026-12-14 reference date.

Two smaller bugs from the same review: the Eval KPI card paired baseline's
12/15 count with the optimized 5.0 avg score (now correctly shows baseline
avg 4.6/5), and the eval runner hard-coded the judge provider to Groq and
wrote benchmark answers into the production cache DB (judge provider now
resolved from the judge model; eval uses an isolated temp cache).

## Decision I made against the AI's approach

The one-shot build delivered a complete repo, including a finished README
results table, and the easy path was to submit it as-is. I decided against
that: I audited before submitting — ran the UI myself, checked the cost
arithmetic against the live exchange rate, tested a Dubai/AED query, and
reviewed the generated code — which is how mistakes 1–3 above were caught
and fixed. I also kept Step 5's final scoring, the scaling answer, and these
notes as my own work instead of delegating final numbers to the agent, so
every claim in the README is one I can reproduce and explain live. My other
steering call, made in the original prompt, was to implement all four
optimizations (retrieval, routing, skip-LLM, caching) rather than the
assignment minimum of one, so the savings could be attributed per-stage
(cache probe and route breakdown) instead of guessed.
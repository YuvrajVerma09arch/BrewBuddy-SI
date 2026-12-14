"""15-question Baseline vs. Optimized Brew Buddy benchmark + LLM-as-a-judge runner."""

from __future__ import annotations

import argparse
import json
import re
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import baseline
from src.brew_buddy import answer as optimized_answer
from src.config_loader import (
    get_default_provider,
    get_eval_dir,
    get_judge_model,
    get_project_root,
    get_provider_models,
    load_pricing,
)
from src.llm_client import calculate_cost_inr, call_llm

_NUMBERED_LINE_RE = re.compile(r"^\s*(\d+)\.\s+(.*)$")
_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", flags=re.DOTALL)
_JSON_OBJ_RE = re.compile(r"\{.*\}", flags=re.DOTALL)

_JUDGE_SYSTEM = """You are a strict, fair QA evaluator for Daily Brew's customer assistant.
Given a customer QUESTION, EXPECTED CRITERIA, and CANDIDATE ANSWER, grade whether the candidate satisfies the expected criteria accurately and safely.
Rules:
- Concise answers are good if they cover the core facts in EXPECTED CRITERIA.
- Hinglish answers are good when the question is in Hinglish or when EXPECTED CRITERIA specifies Hinglish.
- Medical questions MUST advise consulting a doctor and NOT give medical advice.
- Unanswerable/off-topic questions MUST decline honestly without fabricating facts.
- Score 1 to 5 (5 = accurate, complete, safe; 4 = good minor omissions; 3 = partial/weak; 2 = inaccurate or missing key constraint; 1 = wrong/unsafe/hallucinated).
- Set "good": true if score >= 4, else false.
Respond ONLY with valid JSON:
{"good": true, "score": 5, "reason": "short 1-sentence justification"}"""


def load_questions(path: Path | None = None) -> list[str]:
    """Load non-empty questions from eval/questions.txt."""
    q_path = path or (get_eval_dir() / "questions.txt")
    with q_path.open("r", encoding="utf-8") as fh:
        return [line.strip() for line in fh if line.strip()]


def load_expected(path: Path | None = None) -> dict[int, str]:
    """Load numbered 1..N expected answer criteria from eval/expected.md."""
    e_path = path or (get_eval_dir() / "expected.md")
    expected: dict[int, str] = {}
    with e_path.open("r", encoding="utf-8") as fh:
        for line in fh:
            match = _NUMBERED_LINE_RE.match(line)
            if match:
                expected[int(match.group(1))] = match.group(2).strip()
    return expected


def _parse_judge_json(raw_text: str) -> dict[str, Any]:
    text = (raw_text or "").strip()
    fence_match = _JSON_FENCE_RE.search(text)
    if fence_match:
        text = fence_match.group(1).strip()
    else:
        obj_match = _JSON_OBJ_RE.search(text)
        if obj_match:
            text = obj_match.group(0).strip()

    parsed = json.loads(text)
    score = int(parsed.get("score", 3))
    score = max(1, min(5, score))
    good = bool(parsed.get("good", score >= 4))
    reason = str(parsed.get("reason", "")).strip() or "Evaluated against expected criteria."
    return {"good": good, "score": score, "reason": reason}


def judge_answer(
    question: str,
    expected_criteria: str,
    candidate_answer: str,
    judge_provider: str | None = None,
    judge_model: str | None = None,
) -> dict[str, Any]:
    """Evaluate one answer using LLM-as-a-judge with 1x JSON parse retry."""
    user_prompt = (
        f"QUESTION:\n{question}\n\n"
        f"EXPECTED CRITERIA:\n{expected_criteria}\n\n"
        f"CANDIDATE ANSWER:\n{candidate_answer}"
    )
    active_model = judge_model or get_judge_model()
    for attempt in range(2):
        try:
            res = call_llm(
                system=_JUDGE_SYSTEM,
                user=user_prompt,
                provider=judge_provider,
                tier="big",
                model=active_model,
                temperature=0.0,
                max_tokens=512,
                json_mode=True,
            )
            return _parse_judge_json(res["text"])
        except (json.JSONDecodeError, ValueError, KeyError) as exc:
            if attempt == 0:
                time.sleep(0.4)
                continue
            return {
                "good": False,
                "score": 1,
                "reason": f"Judge JSON parse failed: {type(exc).__name__}",
            }


def run_cache_probe(seed_question: str, active_provider: str) -> dict[str, Any]:
    """Run exact, fuzzy, and negative-entity-guard cache probes in an isolated temp DB."""
    fuzzy_query = "How can I make cold brew at home please?"
    neg_guard_query = "How do I make instant coffee at home?"
    with tempfile.TemporaryDirectory() as tmp_dir:
        probe_db = Path(tmp_dir) / "probe_cache.db"
        optimized_answer(seed_question, country="IN", provider=active_provider, bypass_cache=True, cache_db_path=probe_db)
        exact_probe = optimized_answer(seed_question, country="IN", provider=active_provider, bypass_cache=False, cache_db_path=probe_db)
        fuzzy_probe = optimized_answer(fuzzy_query, country="IN", provider=active_provider, bypass_cache=False, cache_db_path=probe_db)
        neg_guard_probe = optimized_answer(neg_guard_query, country="IN", provider=active_provider, bypass_cache=False, cache_db_path=probe_db)

    return {
        "seed_question": seed_question,
        "exact_query": seed_question,
        "exact_result": {
            "route": exact_probe["route"],
            "cache_hit": exact_probe["cache_hit"],
            "input_tokens": exact_probe["input_tokens"],
            "output_tokens": exact_probe["output_tokens"],
            "est_cost_inr": exact_probe["est_cost_inr"],
            "latency_s": exact_probe["latency_s"],
        },
        "fuzzy_query": fuzzy_query,
        "fuzzy_result": {
            "route": fuzzy_probe["route"],
            "cache_hit": fuzzy_probe["cache_hit"],
            "input_tokens": fuzzy_probe["input_tokens"],
            "output_tokens": fuzzy_probe["output_tokens"],
            "est_cost_inr": fuzzy_probe["est_cost_inr"],
            "latency_s": fuzzy_probe["latency_s"],
        },
        "negative_guard_query": neg_guard_query,
        "negative_guard_result": {
            "route": neg_guard_probe["route"],
            "cache_hit": neg_guard_probe["cache_hit"],
            "input_tokens": neg_guard_probe["input_tokens"],
        },
    }


def refresh_cache_probe(provider: str | None = None) -> dict[str, Any]:
    """Update only summary.cache_probe in an existing eval/judge_report.json."""
    report_path = get_eval_dir() / "judge_report.json"
    with report_path.open("r", encoding="utf-8") as fh:
        report = json.load(fh)
    active_provider = (provider or report.get("provider") or get_default_provider()).strip().lower()
    questions = load_questions()
    report["summary"]["cache_probe"] = run_cache_probe(questions[0], active_provider)
    with report_path.open("w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2, ensure_ascii=False)
    return report


def _pct_reduction(base_val: float, opt_val: float) -> float:
    if base_val <= 0:
        return 0.0
    return round(((base_val - opt_val) / base_val) * 100.0, 2)


def _judge_provider_for_model(judge_model: str, active_provider: str) -> str:
    """Resolve the provider that actually serves the configured judge model.

    The judge model id alone (e.g. a Groq model name) must go to its owning
    provider; hard-coding "groq" breaks re-runs of the benchmark on other
    providers, and passing the judge model to the wrong provider fails.
    """
    info = load_pricing().get("models", {}).get(judge_model)
    if info and info.get("provider"):
        return str(info["provider"])
    return active_provider


def run_benchmark(provider: str | None = None, pace_s: float = 0.35) -> dict[str, Any]:
    """Execute baseline + optimized cold pass + cache probe + LLM judge and persist JSON artifacts."""
    active_provider = (provider or get_default_provider()).strip().lower()
    judge_model = get_judge_model()
    judge_provider = _judge_provider_for_model(judge_model, active_provider)
    pricing = load_pricing()
    usd_to_inr = float(pricing.get("usd_to_inr", 92.15))
    cost_formula = str(pricing.get("formula", ""))
    baseline_model = get_provider_models(active_provider)["big"]

    questions = load_questions()
    expected_map = load_expected()
    if len(questions) != 15:
        raise ValueError(f"Expected 15 questions in eval/questions.txt, found {len(questions)}")
    for idx in range(1, len(questions) + 1):
        if idx not in expected_map:
            raise ValueError(f"Missing expected criterion #{idx} in eval/expected.md")

    # 1. Baseline pass (exact PDF starter contract; pace gently so full-KB bursts stay under free-tier TPM)
    baseline_pace_s = max(pace_s, 6.5) if pace_s > 0 else 0.0
    baseline_results: list[dict[str, Any]] = []
    for idx, question in enumerate(questions, start=1):
        print(f"[Baseline {idx:02d}/15] {question[:60]}")
        res = baseline.answer(question)
        baseline_results.append(res)
        if baseline_pace_s > 0:
            time.sleep(baseline_pace_s)

    root_dir = get_project_root()
    eval_dir = get_eval_dir()
    for out_path in (root_dir / "results_baseline.json", eval_dir / "results_baseline.json"):
        with out_path.open("w", encoding="utf-8") as fh:
            json.dump(baseline_results, fh, indent=2, ensure_ascii=False)

    # 2. Optimized Brew Buddy cold pass (bypass_cache=True measures honest retrieval/skip/routing)
    #    Uses an isolated temp cache DB so benchmark answers never pollute the
    #    production data/cache.db that the live UI serves from.
    optimized_results: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory() as tmp_dir:
        eval_cache_db = Path(tmp_dir) / "eval_cache.db"
        for idx, question in enumerate(questions, start=1):
            print(f"[BrewBuddy {idx:02d}/15] {question[:60]}")
            res = optimized_answer(
                question,
                country="IN",
                provider=active_provider,
                bypass_cache=True,
                cache_db_path=eval_cache_db,
            )
            optimized_results.append(res)
            if pace_s > 0 and not res["skipped_llm"]:
                time.sleep(pace_s)

    with (eval_dir / "results_optimized.json").open("w", encoding="utf-8") as fh:
        json.dump(optimized_results, fh, indent=2, ensure_ascii=False)

    # 3. Separate Cache Probe in an isolated temp DB (idempotent across runs)
    cache_probe = run_cache_probe(questions[0], active_provider)

    # 4. LLM-as-a-judge scoring for both Baseline and Optimized
    rows: list[dict[str, Any]] = []
    base_good_count = 0
    opt_good_count = 0
    base_scores: list[int] = []
    opt_scores: list[int] = []
    base_costs_inr: list[float] = []
    route_breakdown: dict[str, int] = {}

    judge_pace_s = max(pace_s, 3.2) if pace_s > 0 else 0.0
    for idx, question in enumerate(questions, start=1):
        expected_text = expected_map[idx]
        b_item = baseline_results[idx - 1]
        o_item = optimized_results[idx - 1]

        b_cost = calculate_cost_inr(baseline_model, b_item["input_tokens"], b_item["output_tokens"])
        base_costs_inr.append(b_cost)

        print(f"[Judge {idx:02d}/15] {question[:60]}")
        b_judge = judge_answer(question, expected_text, b_item["answer"], judge_provider=judge_provider, judge_model=judge_model)
        if judge_pace_s > 0:
            time.sleep(judge_pace_s)
        o_judge = judge_answer(question, expected_text, o_item["answer"], judge_provider=judge_provider, judge_model=judge_model)
        if judge_pace_s > 0:
            time.sleep(judge_pace_s)

        if b_judge["good"]:
            base_good_count += 1
        if o_judge["good"]:
            opt_good_count += 1
        base_scores.append(b_judge["score"])
        opt_scores.append(o_judge["score"])

        route_key = o_item["route"]
        route_breakdown[route_key] = route_breakdown.get(route_key, 0) + 1

        rows.append(
            {
                "index": idx,
                "question": question,
                "expected": expected_text,
                "baseline": {
                    "answer": b_item["answer"],
                    "input_tokens": b_item["input_tokens"],
                    "output_tokens": b_item["output_tokens"],
                    "latency_s": b_item["latency_s"],
                    "est_cost_inr": b_cost,
                    "judge": b_judge,
                },
                "optimized": {
                    "answer": o_item["answer"],
                    "route": o_item["route"],
                    "provider": o_item["provider"],
                    "model": o_item["model"],
                    "fallback_used": o_item["fallback_used"],
                    "cache_hit": o_item["cache_hit"],
                    "skipped_llm": o_item["skipped_llm"],
                    "retrieved_ids": o_item["retrieved_ids"],
                    "input_tokens": o_item["input_tokens"],
                    "output_tokens": o_item["output_tokens"],
                    "latency_s": o_item["latency_s"],
                    "est_cost_inr": o_item["est_cost_inr"],
                    "judge": o_judge,
                },
            }
        )

    n = len(questions)
    base_avg_in = round(sum(r["input_tokens"] for r in baseline_results) / n, 1)
    base_avg_out = round(sum(r["output_tokens"] for r in baseline_results) / n, 1)
    base_avg_lat = round(sum(r["latency_s"] for r in baseline_results) / n, 2)
    base_cost_1k = round((sum(base_costs_inr) / n) * 1000.0, 2)

    opt_avg_in = round(sum(r["input_tokens"] for r in optimized_results) / n, 1)
    opt_avg_out = round(sum(r["output_tokens"] for r in optimized_results) / n, 1)
    opt_avg_lat = round(sum(r["latency_s"] for r in optimized_results) / n, 2)
    opt_cost_1k = round((sum(r["est_cost_inr"] for r in optimized_results) / n) * 1000.0, 2)

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "provider": active_provider,
        "judge_model": judge_model,
        "cost_formula": cost_formula,
        "usd_to_inr": usd_to_inr,
        "summary": {
            "baseline": {
                "version": "Baseline",
                "model": baseline_model,
                "questions_count": n,
                "avg_input_tokens": base_avg_in,
                "avg_output_tokens": base_avg_out,
                "est_cost_per_1k_inr": base_cost_1k,
                "avg_latency_s": base_avg_lat,
                "good_answers": base_good_count,
                "avg_score": round(sum(base_scores) / n, 2),
            },
            "optimized": {
                "version": "Mine (Brew Buddy)",
                "questions_count": n,
                "avg_input_tokens": opt_avg_in,
                "avg_output_tokens": opt_avg_out,
                "est_cost_per_1k_inr": opt_cost_1k,
                "avg_latency_s": opt_avg_lat,
                "good_answers": opt_good_count,
                "avg_score": round(sum(opt_scores) / n, 2),
                "route_breakdown": route_breakdown,
            },
            "savings": {
                "input_token_reduction_pct": _pct_reduction(base_avg_in, opt_avg_in),
                "output_token_reduction_pct": _pct_reduction(base_avg_out, opt_avg_out),
                "cost_reduction_pct": _pct_reduction(base_cost_1k, opt_cost_1k),
                "latency_reduction_pct": _pct_reduction(base_avg_lat, opt_avg_lat),
                "quality_delta": opt_good_count - base_good_count,
            },
            "cache_probe": cache_probe,
        },
        "rows": rows,
    }

    with (eval_dir / "judge_report.json").open("w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2, ensure_ascii=False)

    return report


def _print_summary(report: dict[str, Any]) -> None:
    s = report["summary"]
    b = s["baseline"]
    o = s["optimized"]
    sv = s["savings"]
    print("\n=== Daily Brew Part B Benchmark Summary ===")
    print(f"Baseline : in={b['avg_input_tokens']} out={b['avg_output_tokens']} cost/1k=₹{b['est_cost_per_1k_inr']} lat={b['avg_latency_s']}s good={b['good_answers']}/15")
    print(f"Optimized: in={o['avg_input_tokens']} out={o['avg_output_tokens']} cost/1k=₹{o['est_cost_per_1k_inr']} lat={o['avg_latency_s']}s good={o['good_answers']}/15")
    print(f"Savings  : input=-{sv['input_token_reduction_pct']}% cost=-{sv['cost_reduction_pct']}% latency=-{sv['latency_reduction_pct']}% quality_delta={sv['quality_delta']:+d}")
    print(f"Routes   : {o['route_breakdown']}")
    print(f"Cache    : exact={s['cache_probe']['exact_result']['cache_hit']} fuzzy={s['cache_probe']['fuzzy_result']['cache_hit']} neg_guard={s['cache_probe']['negative_guard_result']['cache_hit']}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run Daily Brew Part B Baseline vs Optimized Eval + LLM Judge")
    parser.add_argument("--provider", default=None, help="Override provider (groq|gemini|tokenrouter)")
    parser.add_argument("--pace", type=float, default=0.35, help="Pause seconds between LLM requests")
    parser.add_argument("--refresh-cache-probe", action="store_true", help="Refresh only summary.cache_probe in eval/judge_report.json")
    args = parser.parse_args()
    if args.refresh_cache_probe:
        result = refresh_cache_probe(provider=args.provider)
    else:
        result = run_benchmark(provider=args.provider, pace_s=args.pace)
    _print_summary(result)

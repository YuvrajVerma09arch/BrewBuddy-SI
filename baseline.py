# baseline.py: the naive version. Sends the WHOLE knowledge base every time.
import glob
import json
import time
from pathlib import Path

from src.llm_client import call_llm as _gateway_call_llm

_ROOT = Path(__file__).resolve().parent


def load_kb():
    paths = sorted(glob.glob("kb/*"))
    if not paths:
        paths = sorted(str(p) for p in (_ROOT / "kb").glob("*"))
    text = ""
    for path in paths:
        with open(path, encoding="utf-8") as fh:
            text += fh.read() + "\n"
    return text


SYSTEM_PROMPT = """You are Brew Buddy, the friendly assistant for Daily Brew coffee.
Answer ONLY using the knowledge base below. If the answer is not in it, say you are not sure and offer to connect the customer to the support team.
Never give medical advice.

KNOWLEDGE BASE:
{kb}
"""


def call_llm(system, user):
    """Plug in your provider here (Claude, OpenAI, Gemini, Groq...).
    Must return: (answer_text, input_tokens, output_tokens).
    Most provider responses include token usage; use those numbers."""
    result = _gateway_call_llm(system=system, user=user, tier="big", temperature=0.2, max_tokens=1024)
    return result["text"], result["input_tokens"], result["output_tokens"]


def answer(question):
    kb = load_kb()
    start = time.time()
    text, tok_in, tok_out = call_llm(SYSTEM_PROMPT.format(kb=kb), question)
    return {
        "question": question,
        "answer": text,
        "input_tokens": tok_in,
        "output_tokens": tok_out,
        "latency_s": round(time.time() - start, 2),
    }


if __name__ == "__main__":
    questions_path = _ROOT / "eval" / "questions.txt"
    with open(questions_path, encoding="utf-8") as fh:
        questions = [q.strip() for q in fh if q.strip()]
    results = [answer(q) for q in questions]

    root_out = _ROOT / "results_baseline.json"
    eval_out = _ROOT / "eval" / "results_baseline.json"
    eval_out.parent.mkdir(parents=True, exist_ok=True)
    with open(root_out, "w", encoding="utf-8") as fh:
        json.dump(results, fh, indent=2, ensure_ascii=False)
    with open(eval_out, "w", encoding="utf-8") as fh:
        json.dump(results, fh, indent=2, ensure_ascii=False)
    print("done:", len(results), "questions")

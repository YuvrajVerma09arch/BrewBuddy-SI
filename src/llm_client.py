"""Unified multi-provider LLM client (Groq, Gemini, TokenRouter) with fallback and INR cost math."""

from __future__ import annotations

import logging
import re
import time
from typing import Any

import httpx

from src.config_loader import (
    VALID_PROVIDERS,
    get_api_key,
    get_default_provider,
    get_provider_models,
    get_tokenrouter_base_url,
    load_pricing,
)

logger = logging.getLogger(__name__)

GROQ_CHAT_URL = "https://api.groq.com/openai/v1/chat/completions"
GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"
DEFAULT_TIMEOUT_S = 25.0
RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}

_THINK_BLOCK_RE = re.compile(r"<think>.*?</think>", flags=re.DOTALL | re.IGNORECASE)
_OPEN_THINK_RE = re.compile(r"<think>.*$", flags=re.DOTALL | re.IGNORECASE)


class LLMProviderError(RuntimeError):
    """Structured error raised when all configured LLM providers fail."""

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}


def strip_thinking(text: str) -> str:
    """Strip <think>...</think> reasoning blocks cleanly for user-facing output."""
    if not text:
        return ""
    cleaned = _THINK_BLOCK_RE.sub("", text)
    # Handle truncated unclosed <think> only if there is non-empty text before it
    if "<think>" in cleaned.lower():
        before = _OPEN_THINK_RE.sub("", cleaned).strip()
        cleaned = before if before else cleaned.replace("<think>", "").replace("</think>", "")
    return cleaned.strip()


def get_model_rates(model: str) -> tuple[float, float, float]:
    """Return (input_per_1m_usd, output_per_1m_usd, usd_to_inr) for a model."""
    pricing = load_pricing()
    usd_to_inr = float(pricing.get("usd_to_inr", 92.15))
    models = pricing.get("models", {})
    info = models.get(model)
    if info is None:
        # Fallback to zero rates only if unknown custom model; log warning once
        logger.warning("llm_pricing_missing model=%s", model)
        return 0.0, 0.0, usd_to_inr
    return float(info["input_per_1m_usd"]), float(info["output_per_1m_usd"]), usd_to_inr


def calculate_cost_inr(model: str, input_tokens: int, output_tokens: int) -> float:
    """Calculate single-request INR cost using config/pricing.json."""
    rate_in, rate_out, usd_to_inr = get_model_rates(model)
    usd_cost = (input_tokens * rate_in + output_tokens * rate_out) / 1_000_000.0
    return round(usd_cost * usd_to_inr, 6)


def calculate_cost_per_1k_inr(model: str, avg_input_tokens: float, avg_output_tokens: float) -> float:
    """Calculate per-1,000-question INR cost using config/pricing.json formula."""
    rate_in, rate_out, usd_to_inr = get_model_rates(model)
    usd_cost_1k = ((avg_input_tokens * rate_in + avg_output_tokens * rate_out) / 1_000_000.0) * 1000.0
    return round(usd_cost_1k * usd_to_inr, 4)


def _build_provider_chain(primary: str | None) -> list[str]:
    requested = (primary or get_default_provider()).strip().lower()
    if requested not in VALID_PROVIDERS:
        raise ValueError(f"Unsupported provider '{primary}'. Choose from {VALID_PROVIDERS}")
    ordered = [requested] + [p for p in VALID_PROVIDERS if p != requested]
    return [p for p in ordered if get_api_key(p) is not None]


def _call_openai_compatible(
    url: str,
    api_key: str,
    model: str,
    system: str,
    user: str,
    temperature: float,
    max_tokens: int,
    timeout_s: float,
    json_mode: bool = False,
) -> tuple[str, int, int]:
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": user})

    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}

    with httpx.Client(timeout=timeout_s) as client:
        resp = client.post(url, headers=headers, json=payload)

    if resp.status_code >= 400:
        # Keep only safe truncated response body, never headers/keys
        body_snippet = resp.text[:300]
        retry_after: float | None = None
        raw_ra = resp.headers.get("retry-after")
        if raw_ra:
            try:
                retry_after = max(1.0, min(15.0, float(raw_ra.strip())))
            except ValueError:
                retry_after = None
        raise _HTTPStatusError(resp.status_code, body_snippet, retry_after=retry_after)

    data = resp.json()
    choices = data.get("choices") or []
    if not choices:
        raise LLMProviderError("EMPTY_RESPONSE", f"No choices returned by model {model}")

    message = choices[0].get("message") or {}
    raw_content = message.get("content") or ""
    clean_text = strip_thinking(raw_content)
    if not clean_text and message.get("reasoning"):
        # Fallback if a reasoning model exhausted tokens before emitting final content
        clean_text = strip_thinking(str(message["reasoning"]))

    usage = data.get("usage") or {}
    in_tok = int(usage.get("prompt_tokens", 0) or 0)
    out_tok = int(usage.get("completion_tokens", 0) or 0)
    return clean_text, in_tok, out_tok


def _call_gemini(
    api_key: str,
    model: str,
    system: str,
    user: str,
    temperature: float,
    max_tokens: int,
    timeout_s: float,
    json_mode: bool = False,
) -> tuple[str, int, int]:
    url = f"{GEMINI_BASE_URL}/{model}:generateContent"
    headers = {
        "x-goog-api-key": api_key,
        "Content-Type": "application/json",
    }
    gen_config: dict[str, Any] = {
        "temperature": temperature,
        "maxOutputTokens": max_tokens,
    }
    if json_mode:
        gen_config["responseMimeType"] = "application/json"

    payload: dict[str, Any] = {
        "contents": [{"role": "user", "parts": [{"text": user}]}],
        "generationConfig": gen_config,
    }
    if system:
        payload["systemInstruction"] = {"parts": [{"text": system}]}

    with httpx.Client(timeout=timeout_s) as client:
        resp = client.post(url, headers=headers, json=payload)

    if resp.status_code >= 400:
        body_snippet = resp.text[:300]
        raise _HTTPStatusError(resp.status_code, body_snippet)

    data = resp.json()
    candidates = data.get("candidates") or []
    if not candidates:
        raise LLMProviderError("EMPTY_RESPONSE", f"No candidates returned by Gemini model {model}")

    parts = (candidates[0].get("content") or {}).get("parts") or []
    text_parts = [p.get("text", "") for p in parts if not p.get("thought", False) and p.get("text")]
    raw_text = "".join(text_parts)
    clean_text = strip_thinking(raw_text)

    usage = data.get("usageMetadata") or {}
    in_tok = int(usage.get("promptTokenCount", 0) or 0)
    cand_tok = int(usage.get("candidatesTokenCount", 0) or 0)
    thought_tok = int(usage.get("thoughtsTokenCount", 0) or 0)
    total_tok = int(usage.get("totalTokenCount", 0) or 0)
    # Gemini usageMetadata may track thoughts separately from candidatesTokenCount
    out_tok = max(cand_tok + thought_tok, total_tok - in_tok) if total_tok > 0 else (cand_tok + thought_tok)
    return clean_text, in_tok, max(0, out_tok)


class _HTTPStatusError(Exception):
    def __init__(self, status_code: int, snippet: str, retry_after: float | None = None) -> None:
        super().__init__(f"HTTP {status_code}: {snippet}")
        self.status_code = status_code
        self.snippet = snippet
        self.retry_after = retry_after


def _invoke_single(
    provider: str,
    model: str,
    system: str,
    user: str,
    temperature: float,
    max_tokens: int,
    timeout_s: float,
    json_mode: bool,
) -> tuple[str, int, int]:
    api_key = get_api_key(provider)
    if not api_key:
        raise LLMProviderError("MISSING_API_KEY", f"API key not configured for provider '{provider}'")

    if provider == "groq":
        return _call_openai_compatible(
            GROQ_CHAT_URL, api_key, model, system, user, temperature, max_tokens, timeout_s, json_mode
        )
    if provider == "tokenrouter":
        url = f"{get_tokenrouter_base_url()}/chat/completions"
        return _call_openai_compatible(
            url, api_key, model, system, user, temperature, max_tokens, timeout_s, json_mode
        )
    if provider == "gemini":
        return _call_gemini(
            api_key, model, system, user, temperature, max_tokens, timeout_s, json_mode
        )
    raise ValueError(f"Unsupported provider: {provider}")


def call_llm(
    system: str,
    user: str,
    provider: str | None = None,
    tier: str = "big",
    model: str | None = None,
    temperature: float = 0.2,
    max_tokens: int = 1024,
    timeout_s: float = DEFAULT_TIMEOUT_S,
    json_mode: bool = False,
) -> dict[str, Any]:
    """Call an LLM provider with 1x retry and automatic cross-provider fallback.

    Returns dict:
        text, provider, model, fallback_used, input_tokens, output_tokens,
        latency_s, est_cost_inr
    """
    normalized_tier = tier.strip().lower()
    if normalized_tier not in ("big", "small"):
        raise ValueError(f"Invalid tier '{tier}'. Expected 'big' or 'small'.")

    requested_provider = (provider or get_default_provider()).strip().lower()
    chain = _build_provider_chain(requested_provider)
    if not chain:
        raise LLMProviderError(
            "NO_PROVIDERS_CONFIGURED",
            "No valid LLM provider API keys found in environment.",
        )

    failures: list[dict[str, Any]] = []
    start_total = time.perf_counter()

    for idx, active_provider in enumerate(chain):
        active_model = model if (idx == 0 and model) else get_provider_models(active_provider)[normalized_tier]
        fallback_used = active_provider != requested_provider

        for attempt in range(2):
            try:
                text, in_tok, out_tok = _invoke_single(
                    provider=active_provider,
                    model=active_model,
                    system=system,
                    user=user,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    timeout_s=timeout_s,
                    json_mode=json_mode,
                )
                latency_s = round(time.perf_counter() - start_total, 3)
                est_cost_inr = calculate_cost_inr(active_model, in_tok, out_tok)
                if fallback_used:
                    logger.warning(
                        "llm_fallback_succeeded requested=%s active=%s model=%s latency_s=%.3f",
                        requested_provider,
                        active_provider,
                        active_model,
                        latency_s,
                    )
                return {
                    "text": text,
                    "provider": active_provider,
                    "model": active_model,
                    "fallback_used": fallback_used,
                    "input_tokens": in_tok,
                    "output_tokens": out_tok,
                    "latency_s": latency_s,
                    "est_cost_inr": est_cost_inr,
                }
            except _HTTPStatusError as exc:
                failures.append(
                    {
                        "provider": active_provider,
                        "model": active_model,
                        "attempt": attempt + 1,
                        "status_code": exc.status_code,
                        "reason": exc.snippet[:160],
                    }
                )
                logger.warning(
                    "llm_http_error provider=%s model=%s status=%s attempt=%d",
                    active_provider,
                    active_model,
                    exc.status_code,
                    attempt + 1,
                )
                if exc.status_code in RETRYABLE_STATUS_CODES and attempt == 0:
                    wait_s = exc.retry_after if (exc.status_code == 429 and exc.retry_after) else 1.0
                    time.sleep(wait_s)
                    continue
                break
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                failures.append(
                    {
                        "provider": active_provider,
                        "model": active_model,
                        "attempt": attempt + 1,
                        "reason": type(exc).__name__,
                    }
                )
                logger.warning(
                    "llm_transport_error provider=%s model=%s error=%s attempt=%d",
                    active_provider,
                    active_model,
                    type(exc).__name__,
                    attempt + 1,
                )
                if attempt == 0:
                    time.sleep(1.0)
                    continue
                break
            except LLMProviderError as exc:
                failures.append(
                    {
                        "provider": active_provider,
                        "model": active_model,
                        "attempt": attempt + 1,
                        "reason": exc.code,
                    }
                )
                break

    raise LLMProviderError(
        "ALL_PROVIDERS_FAILED",
        "All configured LLM providers failed to return a valid completion.",
        details={"requested_provider": requested_provider, "attempts": failures},
    )

"""Centralized configuration and secrets-safe environment loader for Daily Brew."""

from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env", override=False)

VALID_COUNTRIES = ("IN", "AE")
VALID_PROVIDERS = ("groq", "gemini", "tokenrouter")

_DEFAULTS = {
    "DEFAULT_PROVIDER": "groq",
    "GROQ_BIG_MODEL": "openai/gpt-oss-120b",
    "GROQ_SMALL_MODEL": "qwen/qwen3.8-27b",
    "GEMINI_BIG_MODEL": "gemini-3-flash-preview",
    "GEMINI_SMALL_MODEL": "gemini-3.5-flash-lite",
    "TOKENROUTER_MODEL": "deepseek/deepseek-v4.1-flash-1017-free",
    "TOKENROUTER_BASE_URL": "https://api.tokenrouter.com/v1",
    "JUDGE_MODEL": "openai/gpt-oss-120b",
}

_API_KEY_ENV_MAP = {
    "groq": "GROQ_API_KEY",
    "gemini": "GEMINI_API_KEY",
    "tokenrouter": "TOKENROUTER_API_KEY",
}


def get_project_root() -> Path:
    """Return the absolute path to the brewbuddy repository root."""
    return PROJECT_ROOT


def get_kb_dir() -> Path:
    """Return the path to the knowledge base directory."""
    return PROJECT_ROOT / "kb"


def get_data_dir() -> Path:
    """Return the path to the data directory, ensuring it exists."""
    data_dir = PROJECT_ROOT / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    return data_dir


def get_eval_dir() -> Path:
    """Return the path to the eval directory, ensuring it exists."""
    eval_dir = PROJECT_ROOT / "eval"
    eval_dir.mkdir(parents=True, exist_ok=True)
    return eval_dir


def _env_or_default(key: str) -> str:
    value = os.getenv(key, "").strip()
    return value if value else _DEFAULTS[key]


def _is_real_key(value: str | None) -> bool:
    if not value:
        return False
    cleaned = value.strip()
    if not cleaned:
        return False
    lowered = cleaned.lower()
    return not (lowered.startswith("your_") and lowered.endswith("_here"))


def get_api_key(provider: str) -> str | None:
    """Return the configured API key for a provider without logging or exposing it."""
    normalized = provider.strip().lower()
    env_var = _API_KEY_ENV_MAP.get(normalized)
    if not env_var:
        raise ValueError(f"Unsupported provider: {provider}")
    val = os.getenv(env_var, "").strip()
    return val if _is_real_key(val) else None


def get_providers_configured() -> dict[str, bool]:
    """Return boolean readiness per LLM provider (never exposes secret values)."""
    return {provider: get_api_key(provider) is not None for provider in VALID_PROVIDERS}


def get_default_provider() -> str:
    """Return the normalized default LLM provider name."""
    candidate = _env_or_default("DEFAULT_PROVIDER").lower()
    return candidate if candidate in VALID_PROVIDERS else "groq"


def get_judge_model() -> str:
    """Return the configured judge model identifier."""
    return _env_or_default("JUDGE_MODEL")


def get_tokenrouter_base_url() -> str:
    """Return the normalized TokenRouter OpenAI-compatible base URL."""
    return _env_or_default("TOKENROUTER_BASE_URL").rstrip("/")


def get_provider_models(provider: str) -> dict[str, str]:
    """Return big and small model identifiers for the given provider."""
    normalized = provider.strip().lower()
    if normalized == "groq":
        return {
            "big": _env_or_default("GROQ_BIG_MODEL"),
            "small": _env_or_default("GROQ_SMALL_MODEL"),
        }
    if normalized == "gemini":
        return {
            "big": _env_or_default("GEMINI_BIG_MODEL"),
            "small": _env_or_default("GEMINI_SMALL_MODEL"),
        }
    if normalized == "tokenrouter":
        model = _env_or_default("TOKENROUTER_MODEL")
        return {"big": model, "small": model}
    raise ValueError(f"Unsupported provider: {provider}")


@lru_cache(maxsize=1)
def load_countries() -> dict[str, dict[str, Any]]:
    """Load country localization configs from config/countries.json."""
    path = PROJECT_ROOT / "config" / "countries.json"
    with path.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    return data


def get_country_config(country: str) -> dict[str, Any]:
    """Return validated country configuration for 'IN' or 'AE'."""
    code = (country or "").strip().upper()
    countries = load_countries()
    if code not in countries:
        raise ValueError(f"Unsupported country '{country}'. Expected one of: {list(countries.keys())}")
    return countries[code]


@lru_cache(maxsize=1)
def load_pricing() -> dict[str, Any]:
    """Load token pricing and INR conversion rates from config/pricing.json."""
    path = PROJECT_ROOT / "config" / "pricing.json"
    with path.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    return data


def get_public_config() -> dict[str, Any]:
    """Return non-secret public configuration suitable for API exposure."""
    configured = get_providers_configured()
    providers_info = {
        provider: {
            "configured": configured[provider],
            "models": get_provider_models(provider),
        }
        for provider in VALID_PROVIDERS
    }
    return {
        "default_provider": get_default_provider(),
        "judge_model": get_judge_model(),
        "countries": load_countries(),
        "providers": providers_info,
        "pricing": load_pricing(),
    }

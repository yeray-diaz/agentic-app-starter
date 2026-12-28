"""LLM provider selection for the Starter agent.

Reads `LLM_API_KEY` plus optional `LLM_BASE_URL` / `LLM_MODEL` so the same code works with
OpenAI directly or an OpenAI-compatible gateway such as OpenRouter.
"""

from __future__ import annotations

import os

from langchain_core.language_models import BaseChatModel

DEFAULT_MODEL = "gpt-4o-mini"


def build_llm(temperature: float = 0.4) -> BaseChatModel:
    from langchain_openai import ChatOpenAI

    key = os.environ.get("LLM_API_KEY", "").strip()
    base = (os.environ.get("LLM_BASE_URL") or "").strip().rstrip("/")
    model = (os.environ.get("LLM_MODEL") or "").strip() or DEFAULT_MODEL
    kwargs: dict[str, object] = {
        "model": model,
        # Allow graph construction/validation without a key; real invocations need LLM_API_KEY.
        "api_key": key or "not-configured",
        "temperature": temperature,
    }
    if base:
        kwargs["base_url"] = base
    return ChatOpenAI(**kwargs)

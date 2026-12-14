"""LLM provider abstraction. Provider, model and key come from the environment only.

LLM_PROVIDER = mock (default) | groq | openai | azure
  groq   : Groq's OpenAI-compatible endpoint
           GROQ_API_KEY, GROQ_MODEL (default llama-3.3-70b-versatile; must support tool use)
  openai : any OpenAI-compatible chat-completions endpoint (hosted or local)
           LLM_BASE_URL (default https://api.openai.com/v1), LLM_API_KEY, LLM_MODEL
  azure  : Azure OpenAI
           AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_API_KEY, AZURE_OPENAI_DEPLOYMENT, AZURE_OPENAI_API_VERSION
"""
import os

import httpx


class LLMError(Exception):
    pass


def provider() -> str:
    return os.getenv("LLM_PROVIDER", "mock").lower()


def model() -> str:
    p = provider()
    if p == "azure":
        return os.getenv("AZURE_OPENAI_DEPLOYMENT", "")
    if p == "openai":
        return os.getenv("LLM_MODEL", "")
    if p == "groq":
        return os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")
    return "rule-based router"


def info() -> dict:
    return {"provider": provider(), "model": model()}


def chat(messages: list, tools: list) -> dict:
    """One chat-completions call with function tools. Returns the assistant message dict."""
    p = provider()
    body = {"messages": messages, "tools": tools, "tool_choice": "auto", "temperature": 0}
    if p == "azure":
        ep, dep = os.getenv("AZURE_OPENAI_ENDPOINT", "").rstrip("/"), os.getenv("AZURE_OPENAI_DEPLOYMENT", "")
        ver = os.getenv("AZURE_OPENAI_API_VERSION", "")
        key = os.getenv("AZURE_OPENAI_API_KEY", "")
        if not (ep and dep and ver and key):
            raise LLMError("Azure OpenAI is not fully configured (endpoint, deployment, API version, key)")
        url, headers = f"{ep}/openai/deployments/{dep}/chat/completions?api-version={ver}", {"api-key": key}
    elif p == "groq":
        key = os.getenv("GROQ_API_KEY", "")
        if not key:
            raise LLMError("GROQ_API_KEY is not set")
        url, headers = "https://api.groq.com/openai/v1/chat/completions", {"Authorization": f"Bearer {key}"}
        body["model"] = model()
    elif p == "openai":
        base, key = os.getenv("LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/"), os.getenv("LLM_API_KEY", "")
        if not os.getenv("LLM_MODEL"):
            raise LLMError("LLM_MODEL is not set")
        url, headers = f"{base}/chat/completions", ({"Authorization": f"Bearer {key}"} if key else {})
        body["model"] = os.getenv("LLM_MODEL")
    else:
        raise LLMError(f"Provider '{p}' does not call a model")
    try:
        r = httpx.post(url, json=body, headers=headers, timeout=float(os.getenv("LLM_TIMEOUT", "45")))
        r.raise_for_status()
        return r.json()["choices"][0]["message"]
    except (httpx.HTTPError, KeyError, IndexError, ValueError) as e:
        raise LLMError(f"{type(e).__name__}: {e}") from e

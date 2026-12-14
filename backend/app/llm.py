"""LLM provider abstraction. Provider, model and key come from the environment only.

LLM_PROVIDER = mock (default) | groq | openai | azure
  groq   : Groq's OpenAI-compatible endpoint
           GROQ_API_KEY, GROQ_MODEL (default openai/gpt-oss-120b; must support tool use)
  openai : any OpenAI-compatible chat-completions endpoint (hosted or local)
           LLM_BASE_URL (default https://api.openai.com/v1), LLM_API_KEY, LLM_MODEL
  azure  : Azure OpenAI
           AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_API_KEY, AZURE_OPENAI_DEPLOYMENT, AZURE_OPENAI_API_VERSION
"""
import os

import httpx


GROQ_FALLBACKS = ["openai/gpt-oss-120b", "openai/gpt-oss-20b"]


class LLMError(Exception):
    pass


def _env(k: str, default: str = "") -> str:
    """Environment value with stray spaces and quotes removed (a common copy-paste problem with keys)."""
    return os.getenv(k, default).strip().strip('"').strip("'").strip()


def provider() -> str:
    p = _env("LLM_PROVIDER").lower()
    if p in ("", "auto"):  # not chosen: use whichever key is present
        if _env("GROQ_API_KEY"):
            return "groq"
        if _env("AZURE_OPENAI_API_KEY") and _env("AZURE_OPENAI_ENDPOINT"):
            return "azure"
        if _env("LLM_API_KEY") and _env("LLM_MODEL"):
            return "openai"
        return "mock"
    return p


def model() -> str:
    p = provider()
    if p == "azure":
        return _env("AZURE_OPENAI_DEPLOYMENT", "")
    if p == "openai":
        return _env("LLM_MODEL", "")
    if p == "groq":
        return _env("GROQ_MODEL", "openai/gpt-oss-120b")
    return "rule-based router"


def info() -> dict:
    p, hint = provider(), ""
    if p == "mock" and (_env("GROQ_API_KEY") or _env("LLM_API_KEY") or _env("AZURE_OPENAI_API_KEY")):
        hint = "An API key is set but LLM_PROVIDER=mock. Remove LLM_PROVIDER or set it to groq, openai or azure."
    elif p == "groq" and not _env("GROQ_API_KEY"):
        hint = "LLM_PROVIDER=groq but GROQ_API_KEY is empty on the server."
    elif p not in ("mock", "groq", "openai", "azure"):
        hint = f"Unknown LLM_PROVIDER '{p}'. Use groq, openai, azure or mock."
    return {"provider": p, "model": model(), "hint": hint}


def test() -> dict:
    """One small real call, so a wrong key or model shows its actual error instead of a silent fallback."""
    if provider() == "mock":
        return {"ok": False, **info(), "detail": info()["hint"] or "No LLM is configured: no API key was found in the server environment."}
    tool = {"type": "function", "function": {"name": "ping", "description": "Connectivity check.", "parameters": {"type": "object", "properties": {}, "required": []}}}
    try:
        m = chat([{"role": "user", "content": "Call the ping tool."}], [tool])
        used = bool(m.get("tool_calls"))
        return {"ok": True, **info(), "detail": "Model reached and it " + ("called a tool as required." if used else "answered, but did not call the tool. Choose a model that supports tool use.")}
    except LLMError as e:
        return {"ok": False, **info(), "detail": str(e)}


def chat(messages: list, tools: list) -> dict:
    """One chat-completions call with function tools. Returns the assistant message dict."""
    p = provider()
    body = {"messages": messages, "tools": tools, "tool_choice": "auto", "temperature": 0}
    if p == "azure":
        ep, dep = _env("AZURE_OPENAI_ENDPOINT").rstrip("/"), _env("AZURE_OPENAI_DEPLOYMENT", "")
        ver = _env("AZURE_OPENAI_API_VERSION", "")
        key = _env("AZURE_OPENAI_API_KEY", "")
        if not (ep and dep and ver and key):
            raise LLMError("Azure OpenAI is not fully configured (endpoint, deployment, API version, key)")
        url, headers = f"{ep}/openai/deployments/{dep}/chat/completions?api-version={ver}", {"api-key": key}
    elif p == "groq":
        key = _env("GROQ_API_KEY", "")
        if not key:
            raise LLMError("GROQ_API_KEY is not set")
        url, headers = "https://api.groq.com/openai/v1/chat/completions", {"Authorization": f"Bearer {key}"}
        # Groq retires model IDs regularly: if the configured one is gone, try the current production models.
        tried, last = [], None
        for mdl in dict.fromkeys([model()] + GROQ_FALLBACKS):
            body["model"] = mdl
            try:
                r = httpx.post(url, json=body, headers=headers, timeout=float(os.getenv("LLM_TIMEOUT", "45")))
                if r.status_code == 404 and "model" in r.text.lower():
                    tried.append(mdl)
                    last = r
                    continue
                r.raise_for_status()
                if mdl != model():
                    os.environ["GROQ_MODEL"] = mdl  # remember the one that works for this run
                return r.json()["choices"][0]["message"]
            except httpx.HTTPStatusError as e:
                raise LLMError(f"HTTP {e.response.status_code}: {e.response.text[:300]}") from e
            except (httpx.HTTPError, KeyError, IndexError, ValueError) as e:
                raise LLMError(f"{type(e).__name__}: {e}") from e
        raise LLMError(f"HTTP 404 (model not found). Tried: {', '.join(tried)}. Set GROQ_MODEL to a model ID listed in your Groq console. {last.text[:200] if last is not None else ''}")
    elif p == "openai":
        base, key = _env("LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/"), _env("LLM_API_KEY", "")
        if not _env("LLM_MODEL"):
            raise LLMError("LLM_MODEL is not set")
        url, headers = f"{base}/chat/completions", ({"Authorization": f"Bearer {key}"} if key else {})
        body["model"] = _env("LLM_MODEL")
    else:
        raise LLMError(f"Provider '{p}' does not call a model")
    try:
        r = httpx.post(url, json=body, headers=headers, timeout=float(os.getenv("LLM_TIMEOUT", "45")))
        r.raise_for_status()
        return r.json()["choices"][0]["message"]
    except httpx.HTTPStatusError as e:
        why = {401: "the API key was rejected", 403: "access denied for this key", 404: "model or endpoint not found", 429: "rate or quota limit reached"}.get(e.response.status_code, "request rejected")
        raise LLMError(f"HTTP {e.response.status_code} ({why}): {e.response.text[:300]}") from e
    except (httpx.HTTPError, KeyError, IndexError, ValueError) as e:
        raise LLMError(f"{type(e).__name__}: {e}") from e

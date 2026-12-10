"""Provider-independent LLM layer. The app talks to LLMProvider only; swap providers in Integrations.
LLM output is optional polish: every consumer has a deterministic fallback and output is validated."""
import json
import re
import uuid

import httpx
from sqlalchemy.orm import Session

from app.services.integrations import get_credentials, get_integration

_TRANSPORT: httpx.BaseTransport | None = None  # tests inject a mock here

BANNED = re.compile(
    r"(losing (customers|money|revenue|business|sales)|you are losing|you.re losing|missing out on (revenue|sales|customers)|"
    r"your (competitors|customers) are (leaving|choosing)|guarantee[ds]?|\d+\s?%\s?(more|increase|growth)|"
    r"your (revenue|turnover|budget) (is|of))", re.I)


class LLMError(Exception):
    pass


def is_safe_copy(text: str) -> bool:
    """Rejects unsupported claims about losses, revenue or guaranteed results."""
    return bool(text and text.strip()) and not BANNED.search(text)


class LLMProvider:
    name = "base"

    def complete(self, system: str, prompt: str, max_tokens: int = 700) -> str:
        raise NotImplementedError


class AnthropicProvider(LLMProvider):
    name = "anthropic"

    def __init__(self, api_key: str, model: str, base_url: str = "https://api.anthropic.com"):
        self.api_key, self.model, self.base_url = api_key, model, base_url.rstrip("/")

    def complete(self, system, prompt, max_tokens=700):
        try:
            with httpx.Client(timeout=40, transport=_TRANSPORT) as c:
                r = c.post(f"{self.base_url}/v1/messages", headers={
                    "x-api-key": self.api_key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
                    json={"model": self.model, "max_tokens": max_tokens, "system": system,
                          "messages": [{"role": "user", "content": prompt}]})
        except httpx.HTTPError as exc:
            raise LLMError(f"Network error ({exc.__class__.__name__}).")
        if r.status_code != 200:
            raise LLMError(f"Provider returned {r.status_code}.")
        return "".join(b.get("text", "") for b in r.json().get("content", []) if b.get("type") == "text")


class OpenAICompatProvider(LLMProvider):
    name = "openai_compatible"

    def __init__(self, api_key: str, model: str, base_url: str = "https://api.openai.com/v1"):
        self.api_key, self.model, self.base_url = api_key, model, base_url.rstrip("/")

    def complete(self, system, prompt, max_tokens=700):
        try:
            with httpx.Client(timeout=40, transport=_TRANSPORT) as c:
                r = c.post(f"{self.base_url}/chat/completions", headers={"Authorization": f"Bearer {self.api_key}"},
                           json={"model": self.model, "max_tokens": max_tokens,
                                 "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]})
        except httpx.HTTPError as exc:
            raise LLMError(f"Network error ({exc.__class__.__name__}).")
        if r.status_code != 200:
            raise LLMError(f"Provider returned {r.status_code}.")
        return r.json()["choices"][0]["message"]["content"]


def provider_from_creds(creds: dict) -> LLMProvider:
    if not creds.get("api_key") or not creds.get("model"):
        raise LLMError("API key and model name are both required.")
    kind = (creds.get("provider") or "anthropic").lower()
    if kind == "anthropic":
        return AnthropicProvider(creds["api_key"], creds["model"], creds.get("base_url") or "https://api.anthropic.com")
    if kind in ("openai", "openai_compatible"):
        return OpenAICompatProvider(creds["api_key"], creds["model"], creds.get("base_url") or "https://api.openai.com/v1")
    raise LLMError(f"Unknown provider '{kind}'. Use 'anthropic' or 'openai_compatible'.")


def get_llm(db: Session, org_id: uuid.UUID) -> LLMProvider | None:
    integ = get_integration(db, org_id, "llm")
    if not integ or integ.status != "connected":
        return None
    try:
        return provider_from_creds(get_credentials(db, org_id, "llm"))
    except LLMError:
        return None


def test_llm(creds: dict) -> tuple[bool, str | None]:
    try:
        out = provider_from_creds(creds).complete("Reply with the single word OK.", "ping", 10)
        return (True, None) if out.strip() else (False, "Empty response.")
    except LLMError as exc:
        return False, str(exc)


def parse_json_object(text: str) -> dict | None:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        data = json.loads(m.group(0))
        return data if isinstance(data, dict) else None
    except ValueError:
        return None

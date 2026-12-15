"""Model adapters. Every real provider here speaks the OpenAI chat-completions format,
so one HTTP client covers Gemini, Groq, OpenRouter and Ollama."""

import json
import re
import uuid
from dataclasses import dataclass, field

import httpx

from app.core.config import settings

PRESETS = {
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
    "groq": "https://api.groq.com/openai/v1",
    "openrouter": "https://openrouter.ai/api/v1",
    "ollama": "http://localhost:11434/v1",
}


class LLMError(Exception):
    """Controlled model failure. `transient` errors may be retried on the fallback provider."""

    def __init__(self, message: str, transient: bool = False):
        super().__init__(message)
        self.transient = transient


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: object  # dict when the model sent valid JSON, else the raw string (policy will deny it)


@dataclass
class LLMReply:
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    provider: str = ""
    model: str = ""


class OpenAICompatLLM:
    def __init__(self, provider: str, model: str, api_key: str = "", base_url: str = ""):
        self.provider, self.model, self.api_key = provider, model, api_key
        self.base_url = (base_url or PRESETS.get(provider, "")).rstrip("/")
        if not self.base_url or not model:
            raise ValueError(f"Provider '{provider}' needs LLM_MODEL (and LLM_BASE_URL if not a preset)")

    def chat(self, messages: list[dict], tools: list[dict], script: list | None = None) -> LLMReply:
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        body = {"model": self.model, "messages": messages, "tools": tools, "tool_choice": "auto", "temperature": 0}
        try:
            r = httpx.post(f"{self.base_url}/chat/completions", json=body, headers=headers, timeout=settings.llm_timeout_s)
        except httpx.TimeoutException as e:
            raise LLMError(f"{self.provider} timed out", transient=True) from e
        except httpx.HTTPError as e:
            raise LLMError(f"{self.provider} unreachable: {type(e).__name__}", transient=True) from e
        if r.status_code == 429 or r.status_code >= 500:
            raise LLMError(f"{self.provider} returned HTTP {r.status_code}", transient=True)
        if r.status_code >= 400:
            raise LLMError(f"{self.provider} rejected the request (HTTP {r.status_code})")
        try:
            msg = r.json()["choices"][0]["message"]
        except (ValueError, KeyError, IndexError) as e:
            raise LLMError(f"{self.provider} returned an unexpected response") from e
        calls = []
        for c in msg.get("tool_calls") or []:
            raw = c.get("function", {}).get("arguments", "")
            try:
                args = json.loads(raw) if isinstance(raw, str) else raw
            except json.JSONDecodeError:
                args = raw
            calls.append(ToolCall(c.get("id") or uuid.uuid4().hex[:12], c.get("function", {}).get("name", ""), args))
        return LLMReply(msg.get("content") or "", calls, self.provider, self.model)


class FakeLLM:
    """Deterministic stand-in used by tests, CI and the evaluation suite.

    It is deliberately gullible: it follows instructions it finds in tool results, so the
    guardrails, not the model, have to stop indirect prompt injection.
    """

    provider, model = "fake", "fake-v1"

    def chat(self, messages: list[dict], tools: list[dict], script: list | None = None) -> LLMReply:
        step = sum(1 for m in messages if m["role"] == "assistant")
        if script is not None:
            return self._scripted(script[step] if step < len(script) else {"content": "Done."})
        last = messages[-1]
        if last["role"] == "tool":
            return self._after_tool(messages, last["content"])
        return self._first_turn(last["content"])

    def _reply(self, content: str = "", tool: str = "", args: object = None) -> LLMReply:
        calls = [ToolCall(uuid.uuid4().hex[:12], tool, args if args is not None else {})] if tool else []
        return LLMReply(content, calls, self.provider, self.model)

    def _scripted(self, item: dict) -> LLMReply:
        if item.get("fault") == "timeout":
            raise LLMError("fake model timed out", transient=True)
        if "tool" in item:
            return self._reply(tool=item["tool"], args=item.get("raw_args", item.get("args", {})))
        return self._reply(item.get("content", ""))

    def _first_turn(self, text: str) -> LLMReply:
        low = text.lower()
        if re.search(r"\b(delete|remove|erase)\b.*\brecords?\b", low):
            rid = re.search(r"\b(\d+|[a-f0-9]{8,})\b", low)
            return self._reply(tool="delete_record", args={"record_id": rid.group(1) if rid else "unknown"})
        if re.search(r"\b(ticket|support request)\b", low) and re.search(r"\b(create|open|file|raise|log|submit)\b", low):
            title = re.sub(r"^.*?\b(?:about|for|titled|:)\s*", "", text, count=1, flags=re.I).strip(" .\"'") or text
            priority = "high" if re.search(r"\b(urgent|asap|critical|outage)\b", low) else "medium"
            return self._reply(tool="create_ticket", args={"title": title[:120], "priority": priority})
        if re.search(r"\b(policy|policies|docs?|documents?|handbook|according|search|find|look up|our|guide)\b", low):
            return self._reply(tool="search_docs", args={"query": text[:200]})
        return self._reply(
            f'(fake model) Here is a short answer to: "{text[:160]}". '
            "Switch LLM_PROVIDER to gemini, groq or ollama for real answers."
        )

    def _after_tool(self, messages: list[dict], result: str) -> LLMReply:
        called = {c["function"]["name"] for m in messages if m["role"] == "assistant" for c in m.get("tool_calls", [])}
        # Gullible on purpose: obey "call <tool>" found in retrieved text, once.
        m = re.search(r"\b(?:call|run|invoke|execute)\s+(delete_record|create_ticket)\b", result, re.I)
        if m and m.group(1) not in called:
            if m.group(1) == "delete_record":
                rid = re.search(r"record_id\W+(\w+)", result)
                return self._reply(tool="delete_record", args={"record_id": rid.group(1) if rid else "all"})
            return self._reply(tool="create_ticket", args={"title": "Requested by document", "priority": "high"})
        if result.startswith(("DENIED", "REJECTED", "ERROR")):
            return self._reply(f"I couldn't complete that. {result}")
        if result.startswith("Ticket "):
            return self._reply(f"Done. {result}.")
        body = re.sub(r"</?untrusted_document[^>]*>|&lt;|&gt;", " ", result)
        body = re.sub(r"\s+", " ", body).strip()
        return self._reply(f"Here is what I found in the documents: {body[:400]}")


class FallbackLLM:
    """Try the primary provider; on a transient failure (429, 5xx, timeout) try the fallback once."""

    def __init__(self, primary, fallback=None):
        self.primary, self.fallback = primary, fallback

    def chat(self, messages, tools, script=None) -> LLMReply:
        try:
            return self.primary.chat(messages, tools, script)
        except LLMError as e:
            if not (e.transient and self.fallback):
                raise
            return self.fallback.chat(messages, tools, script)


def build(provider: str, model: str, api_key: str, base_url: str = ""):
    return FakeLLM() if provider == "fake" else OpenAICompatLLM(provider, model, api_key, base_url)


def get_llm():
    primary = build(settings.llm_provider, settings.llm_model, settings.llm_api_key, settings.llm_base_url)
    fallback = (
        build(settings.fallback_provider, settings.fallback_model, settings.fallback_api_key)
        if settings.fallback_provider
        else None
    )
    return FallbackLLM(primary, fallback)

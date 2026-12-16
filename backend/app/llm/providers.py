"""Model adapters. Groq, OpenRouter and Ollama speak the OpenAI chat-completions format;
Gemini uses Google's native generateContent API (its OpenAI-compatible endpoint can hang)."""

import json
import logging
import re
import time
import uuid
from dataclasses import dataclass, field

import httpx

from app.core.config import settings

log = logging.getLogger("sentinel.llm")

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models"
PRESETS = {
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
    signature: str = ""  # Gemini thought signature; must be sent back with the call on the next turn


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
        # Drop Gemini-only fields so a fallback provider gets plain OpenAI-format messages.
        clean = [
            {**m, "tool_calls": [{k: v for k, v in c.items() if k != "thought_signature"} for c in m["tool_calls"]]}
            if m.get("tool_calls")
            else m
            for m in messages
        ]
        body = {"model": self.model, "messages": clean, "tools": tools, "tool_choice": "auto", "temperature": 0}
        data = _post(self.provider, f"{self.base_url}/chat/completions", body, headers)
        try:
            msg = data["choices"][0]["message"]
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


def _post(provider: str, url: str, body: dict, headers: dict) -> dict:
    """POST JSON and map every failure to a controlled LLMError."""
    try:
        for attempt in range(settings.llm_retries + 1):
            r = httpx.post(url, json=body, headers=headers, timeout=settings.llm_timeout_s)
            if r.status_code not in (429, 503) or attempt == settings.llm_retries:
                break
            time.sleep(2 * (attempt + 1))  # free tiers often clear a busy/quota error within seconds
    except httpx.TimeoutException as e:
        raise LLMError(f"{provider} timed out", transient=True) from e
    except httpx.HTTPError as e:
        raise LLMError(f"{provider} unreachable: {type(e).__name__}", transient=True) from e
    if r.status_code == 429 or r.status_code >= 500:
        raise LLMError(f"{provider} returned HTTP {r.status_code}", transient=True)
    if r.status_code >= 400:
        raise LLMError(f"{provider} rejected the request (HTTP {r.status_code}): {r.text[:200]}")
    try:
        return r.json()
    except ValueError as e:
        raise LLMError(f"{provider} returned an unexpected response") from e


class GeminiLLM:
    """Google's native Gemini API. Converts the OpenAI-style messages the agent keeps."""

    provider = "gemini"

    def __init__(self, model: str, api_key: str):
        if not model or not api_key:
            raise ValueError("Gemini needs LLM_MODEL and LLM_API_KEY")
        self.model, self.api_key = model, api_key

    def chat(self, messages: list[dict], tools: list[dict], script: list | None = None) -> LLMReply:
        system = "\n".join(m["content"] for m in messages if m["role"] == "system")
        names: dict[str, str] = {}  # tool_call id -> tool name, for functionResponse parts
        contents = []
        for m in messages:
            if m["role"] == "user":
                contents.append({"role": "user", "parts": [{"text": m["content"]}]})
            elif m["role"] == "assistant":
                parts = [{"text": m["content"]}] if m.get("content") else []
                for c in m.get("tool_calls", []):
                    names[c["id"]] = c["function"]["name"]
                    try:
                        args = json.loads(c["function"]["arguments"])
                    except (json.JSONDecodeError, TypeError):
                        args = {}
                    part = {"functionCall": {"name": c["function"]["name"], "args": args if isinstance(args, dict) else {}}}
                    if c.get("thought_signature"):
                        part["thoughtSignature"] = c["thought_signature"]
                    parts.append(part)
                contents.append({"role": "model", "parts": parts or [{"text": ""}]})
            elif m["role"] == "tool":
                name = names.get(m["tool_call_id"], "tool")
                contents.append(
                    {"role": "user", "parts": [{"functionResponse": {"name": name, "response": {"result": m["content"]}}}]}
                )
        body = {
            "contents": contents,
            "tools": [
                {
                    "functionDeclarations": [
                        {
                            "name": t["function"]["name"],
                            "description": t["function"]["description"],
                            "parametersJsonSchema": t["function"]["parameters"],
                        }
                        for t in tools
                    ]
                }
            ],
            "generationConfig": {"temperature": 0},
        }
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        data = _post("gemini", f"{GEMINI_URL}/{self.model}:generateContent", body, {"x-goog-api-key": self.api_key})
        try:
            parts = data["candidates"][0]["content"].get("parts", [])
        except (KeyError, IndexError) as e:
            reason = data.get("promptFeedback", {}).get("blockReason") or "no candidates"
            raise LLMError(f"gemini returned no answer ({reason})") from e
        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        calls = [
            ToolCall(
                uuid.uuid4().hex[:12],
                p["functionCall"].get("name", ""),
                p["functionCall"].get("args", {}),
                p.get("thoughtSignature", ""),
            )
            for p in parts
            if "functionCall" in p
        ]
        return LLMReply(text, calls, "gemini", self.model)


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


def preflight(provider: str, model: str, api_key: str, base_url: str = "") -> None:
    """Fail fast at startup if the configured model is missing or can't call tools.

    Only a definite answer stops startup; a network error just warns, so the app still runs
    when the model host is temporarily down (runs then fail safely).
    """
    try:
        if provider == "gemini" and not base_url:
            r = httpx.get(f"{GEMINI_URL}/{model}", headers={"x-goog-api-key": api_key}, timeout=15)
            if r.status_code in (400, 404):
                raise RuntimeError(
                    f"Gemini model '{model}' is not available to this API key. Set LLM_MODEL to a model "
                    "your key lists, e.g. gemini-flash-lite-latest."
                )
            if r.status_code in (401, 403):
                raise RuntimeError("Gemini rejected the API key. Check LLM_API_KEY in .env.")
        elif provider == "ollama":
            root = (base_url or PRESETS["ollama"]).rstrip("/").removesuffix("/v1")
            r = httpx.post(f"{root}/api/show", json={"model": model}, timeout=15)
            if r.status_code == 404:
                raise RuntimeError(f"Ollama has no model '{model}'. Run: ollama pull {model}")
            if r.status_code == 200 and "tools" not in r.json().get("capabilities", ["tools"]):
                raise RuntimeError(f"Ollama model '{model}' does not support tool calling. Use qwen3 or llama3.1/3.2.")
    except httpx.HTTPError as e:
        log.warning("Could not reach %s to check model '%s' (%s); continuing.", provider, model, type(e).__name__)


def build(provider: str, model: str, api_key: str, base_url: str = ""):
    if provider == "fake":
        return FakeLLM()
    if provider == "gemini" and not base_url:
        return GeminiLLM(model, api_key)
    return OpenAICompatLLM(provider, model, api_key, base_url)


def get_llm():
    primary = build(settings.llm_provider, settings.llm_model, settings.llm_api_key, settings.llm_base_url)
    fallback = (
        build(settings.fallback_provider, settings.fallback_model, settings.fallback_api_key)
        if settings.fallback_provider
        else None
    )
    return FallbackLLM(primary, fallback)

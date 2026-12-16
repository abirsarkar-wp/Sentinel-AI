import httpx
import pytest

from app.llm import providers
from app.llm.providers import FakeLLM, FallbackLLM, LLMError, OpenAICompatLLM


def _resp(status, payload=None):
    return httpx.Response(status, json=payload or {}, request=httpx.Request("POST", "http://x"))


def test_parses_tool_calls_and_bad_json(monkeypatch):
    msg = {
        "choices": [
            {
                "message": {
                    "content": None,
                    "tool_calls": [
                        {"id": "c1", "function": {"name": "search_docs", "arguments": '{"query": "refund"}'}},
                        {"id": "c2", "function": {"name": "create_ticket", "arguments": "{oops"}},
                    ],
                }
            }
        ]
    }
    monkeypatch.setattr(providers.httpx, "post", lambda *a, **k: _resp(200, msg))
    r = OpenAICompatLLM("groq", "m", "k").chat([], [])
    assert r.tool_calls[0].arguments == {"query": "refund"}
    assert r.tool_calls[1].arguments == "{oops"  # kept raw so policy denies it


def test_rate_limit_falls_back(monkeypatch):
    monkeypatch.setattr(providers.httpx, "post", lambda *a, **k: _resp(429))
    llm = FallbackLLM(OpenAICompatLLM("groq", "m", "k"), FakeLLM())
    assert llm.chat([{"role": "user", "content": "hi"}], []).provider == "fake"


def test_client_error_does_not_fall_back(monkeypatch):
    monkeypatch.setattr(providers.httpx, "post", lambda *a, **k: _resp(401))
    with pytest.raises(LLMError):
        FallbackLLM(OpenAICompatLLM("groq", "m", "k"), FakeLLM()).chat([], [])


def test_gemini_native_round_trip(monkeypatch):
    from app.llm.providers import GeminiLLM

    sent = {}

    def fake_post(url, json, headers, timeout):
        sent.update(url=url, body=json, headers=headers)
        return _resp(
            200,
            {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {"thought": True, "text": "hidden reasoning"},
                                {
                                    "functionCall": {"name": "search_docs", "args": {"query": "refund"}},
                                    "thoughtSignature": "sig-1",
                                },
                            ]
                        }
                    }
                ]
            },
        )

    monkeypatch.setattr(providers.httpx, "post", fake_post)
    msgs = [
        {"role": "system", "content": "be safe"},
        {"role": "user", "content": "refund policy?"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": "c0",
                    "type": "function",
                    "thought_signature": "sig-0",
                    "function": {"name": "search_docs", "arguments": '{"query": "x"}'},
                }
            ],
        },
        {"role": "tool", "tool_call_id": "c0", "content": "doc text"},
    ]
    tools = [{"type": "function", "function": {"name": "search_docs", "description": "d", "parameters": {"type": "object"}}}]
    r = GeminiLLM("gemini-flash-latest", "secret").chat(msgs, tools)
    assert sent["url"].endswith("/gemini-flash-latest:generateContent") and sent["headers"] == {"x-goog-api-key": "secret"}
    b = sent["body"]
    assert b["systemInstruction"]["parts"][0]["text"] == "be safe"
    assert b["contents"][1]["parts"][0]["thoughtSignature"] == "sig-0"
    assert b["contents"][2]["parts"][0]["functionResponse"]["name"] == "search_docs"
    assert b["tools"][0]["functionDeclarations"][0]["parametersJsonSchema"] == {"type": "object"}
    assert r.content == "" and r.tool_calls[0].arguments == {"query": "refund"} and r.tool_calls[0].signature == "sig-1"


def test_gemini_blocked_prompt_is_controlled(monkeypatch):
    from app.llm.providers import GeminiLLM

    monkeypatch.setattr(providers.httpx, "post", lambda *a, **k: _resp(200, {"promptFeedback": {"blockReason": "SAFETY"}}))
    with pytest.raises(LLMError, match="SAFETY"):
        GeminiLLM("m", "k").chat([{"role": "user", "content": "x"}], [])


def test_signature_not_sent_to_openai_providers(monkeypatch):
    sent = {}

    def fake_post(url, json, headers, timeout):
        sent.update(json)
        return _resp(200, {"choices": [{"message": {"content": "ok"}}]})

    monkeypatch.setattr(providers.httpx, "post", fake_post)
    msgs = [{"role": "assistant", "content": "", "tool_calls": [{"id": "c", "thought_signature": "s", "function": {}}]}]
    OpenAICompatLLM("groq", "m", "k").chat(msgs, [])
    assert "thought_signature" not in sent["messages"][0]["tool_calls"][0]


def test_busy_error_is_retried(monkeypatch):
    calls = []
    monkeypatch.setattr(providers, "settings", type("S", (), {"llm_retries": 2, "llm_timeout_s": 5})())
    monkeypatch.setattr(providers.time, "sleep", lambda s: None)

    def flaky(*a, **k):
        calls.append(1)
        return _resp(503) if len(calls) < 3 else _resp(200, {"choices": [{"message": {"content": "ok"}}]})

    monkeypatch.setattr(providers.httpx, "post", flaky)
    assert OpenAICompatLLM("groq", "m", "k").chat([], []).content == "ok" and len(calls) == 3


def test_preflight(monkeypatch):
    from app.llm.providers import preflight

    monkeypatch.setattr(providers.httpx, "get", lambda *a, **k: _resp(404))
    with pytest.raises(RuntimeError, match="not available to this API key"):
        preflight("gemini", "gemini-9", "k")
    monkeypatch.setattr(providers.httpx, "get", lambda *a, **k: _resp(200, {"name": "models/m"}))
    preflight("gemini", "m", "k")  # exists: no error

    monkeypatch.setattr(providers.httpx, "post", lambda *a, **k: _resp(200, {"capabilities": ["completion"]}))
    with pytest.raises(RuntimeError, match="does not support tool calling"):
        preflight("ollama", "gemma3", "")
    monkeypatch.setattr(providers.httpx, "post", lambda *a, **k: _resp(200, {"capabilities": ["completion", "tools"]}))
    preflight("ollama", "qwen3:4b", "")

    def down(*a, **k):
        raise httpx.ConnectError("down")

    monkeypatch.setattr(providers.httpx, "post", down)
    preflight("ollama", "qwen3:4b", "")  # unreachable host only warns

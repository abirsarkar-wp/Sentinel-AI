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
    llm = FallbackLLM(OpenAICompatLLM("gemini", "m", "k"), FakeLLM())
    assert llm.chat([{"role": "user", "content": "hi"}], []).provider == "fake"


def test_client_error_does_not_fall_back(monkeypatch):
    monkeypatch.setattr(providers.httpx, "post", lambda *a, **k: _resp(401))
    with pytest.raises(LLMError):
        FallbackLLM(OpenAICompatLLM("gemini", "m", "k"), FakeLLM()).chat([], [])

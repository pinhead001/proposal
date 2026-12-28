import importlib
import json
from types import SimpleNamespace
from unittest.mock import patch

import httpx2
import pytest
from anthropic import Anthropic
from openai import AzureOpenAI

from app.services.llm import azure_client, claude_client
from app.services.llm.errors import LLMEmptyResponseError, LLMRefusalError, LLMTruncatedError


def _block(block_type: str, text: str = "") -> SimpleNamespace:
    if block_type == "text":
        return SimpleNamespace(type="text", text=text)
    return SimpleNamespace(type=block_type, thinking="")


def _claude_response(stop_reason: str = "end_turn", blocks: list | None = None) -> SimpleNamespace:
    return SimpleNamespace(stop_reason=stop_reason, content=blocks or [], stop_details=None)


# --- Claude response handling ---

def test_claude_text_follows_thinking_block():
    response = _claude_response(blocks=[_block("thinking"), _block("text", "Section body.")])
    assert claude_client.extract_text(response) == "Section body."


def test_claude_joins_multiple_text_blocks():
    response = _claude_response(blocks=[_block("text", "Part one. "), _block("text", "Part two.")])
    assert claude_client.extract_text(response) == "Part one. Part two."


def test_claude_refusal_raises():
    with pytest.raises(LLMRefusalError):
        claude_client.extract_text(_claude_response("refusal"))


def test_claude_truncation_raises():
    response = _claude_response("max_tokens", [_block("text", "Cut off mid-sent")])
    with pytest.raises(LLMTruncatedError):
        claude_client.extract_text(response)


def test_claude_thinking_only_raises_empty():
    with pytest.raises(LLMEmptyResponseError):
        claude_client.extract_text(_claude_response(blocks=[_block("thinking")]))


def test_claude_request_omits_temperature():
    options = claude_client._request_options()
    assert "temperature" not in options
    assert options["model"] == "claude-opus-5-5"
    assert options["output_config"] == {"effort": "medium"}


def test_claude_request_without_fallback():
    with patch.object(claude_client, "LLM_REFUSAL_FALLBACK", False):
        options = claude_client._request_options()
    assert "betas" not in options
    assert "fallbacks" not in options


def test_claude_wire_request_and_response():
    """Drive the real SDK client to check the request it sends and the parsing of a reply."""
    captured: dict = {}

    def handler(request: httpx2.Request) -> httpx2.Response:
        captured["headers"] = request.headers
        captured["body"] = json.loads(request.content)
        return httpx2.Response(200, json={
            "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
            "content": [
                {"type": "thinking", "thinking": "", "signature": "sig"},
                {"type": "text", "text": "Generated section."},
            ],
            "stop_reason": "end_turn", "stop_sequence": None,
            "usage": {"input_tokens": 10, "output_tokens": 5},
        })

    client = Anthropic(api_key="test", http_client=httpx2.Client(transport=httpx2.MockTransport(handler)))
    with patch.object(claude_client, "_get_client", return_value=client):
        assert claude_client.call_claude("Write it") == "Generated section."

    body = captured["body"]
    assert body["model"] == "claude-opus-5-5"
    assert body["max_tokens"] == 16000
    assert body["output_config"] == {"effort": "medium"}
    assert body["fallbacks"] == "default"
    assert "temperature" not in body
    assert "thinking" not in body
    assert claude_client.FALLBACK_BETA in captured["headers"]["anthropic-beta"]
    # SDK 2.x: API version 2026-10-21, and the key goes in Authorization rather than X-Api-Key.
    assert captured["headers"]["anthropic-version"] == "2026-10-21"
    assert captured["headers"]["authorization"] == "Bearer test"


# --- Azure response handling ---

def _azure_response(content: str | None, finish_reason: str = "stop") -> SimpleNamespace:
    message = SimpleNamespace(content=content)
    return SimpleNamespace(choices=[SimpleNamespace(message=message, finish_reason=finish_reason)])


def test_azure_returns_text():
    assert azure_client.extract_text(_azure_response("Body")) == "Body"


def test_azure_none_content_raises_empty():
    with pytest.raises(LLMEmptyResponseError):
        azure_client.extract_text(_azure_response(None))


def test_azure_no_choices_raises_empty():
    with pytest.raises(LLMEmptyResponseError):
        azure_client.extract_text(SimpleNamespace(choices=[]))


def test_azure_content_filter_raises_refusal():
    with pytest.raises(LLMRefusalError):
        azure_client.extract_text(_azure_response(None, "content_filter"))


def test_azure_length_raises_truncated():
    with pytest.raises(LLMTruncatedError):
        azure_client.extract_text(_azure_response("partial", "length"))


def test_azure_wire_request_and_response():
    """Drive the real SDK client to check the request it sends and the parsing of a reply."""
    captured: dict = {}

    def handler(request: httpx2.Request) -> httpx2.Response:
        captured["url"] = str(request.url)
        captured["headers"] = request.headers
        captured["body"] = json.loads(request.content)
        return httpx2.Response(200, json={
            "id": "c1", "object": "chat.completion", "created": 1, "model": "gpt-4o",
            "choices": [{"index": 0, "finish_reason": "stop",
                         "message": {"role": "assistant", "content": "Azure section."}}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
        })

    client = AzureOpenAI(
        api_key="test", api_version="2024-02-15-preview", azure_endpoint="https://example.openai.azure.com",
        http_client=httpx2.Client(transport=httpx2.MockTransport(handler)),
    )
    with patch.object(azure_client, "_get_client", return_value=client):
        assert azure_client.call_azure("Write it") == "Azure section."

    assert captured["url"] == (
        "https://example.openai.azure.com/openai/deployments/gpt-4o/chat/completions"
        "?api-version=2024-02-15-preview"
    )
    assert captured["headers"]["api-key"] == "test"
    body = captured["body"]
    assert body["messages"] == [{"role": "user", "content": "Write it"}]
    assert body["max_tokens"] == 16000
    assert body["temperature"] == 0.3


# --- Config parsing ---

@pytest.fixture
def reload_config(monkeypatch):
    import app.core.config as config

    def _reload(**env: str):
        for key, value in env.items():
            monkeypatch.setenv(key, value)
        return importlib.reload(config)

    yield _reload
    monkeypatch.undo()
    importlib.reload(config)


def test_blank_api_key_means_no_auth(reload_config):
    assert reload_config(PROPOSAL_API_KEY="").API_KEY is None
    assert reload_config(PROPOSAL_API_KEY="   ").API_KEY is None


def test_api_key_is_kept_when_set(reload_config):
    assert reload_config(PROPOSAL_API_KEY="secret").API_KEY == "secret"


def test_cors_origins_are_stripped(reload_config):
    config = reload_config(CORS_ORIGINS="https://a.com, https://b.com ,")
    assert config.CORS_ORIGINS == ["https://a.com", "https://b.com"]


def test_invalid_effort_falls_back_to_default(reload_config):
    assert reload_config(LLM_EFFORT="extreme").LLM_EFFORT == "medium"


def test_invalid_numbers_fall_back_to_defaults(reload_config):
    config = reload_config(LLM_MAX_TOKENS="lots", LLM_TIMEOUT_SECONDS="soon")
    assert config.LLM_MAX_TOKENS == 16000
    assert config.LLM_TIMEOUT_SECONDS == 300.0


def test_fallback_flag_parsing(reload_config):
    assert reload_config(LLM_REFUSAL_FALLBACK="false").LLM_REFUSAL_FALLBACK is False
    assert reload_config(LLM_REFUSAL_FALLBACK="maybe").LLM_REFUSAL_FALLBACK is True

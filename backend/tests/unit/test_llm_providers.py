"""OpenAI-compatible / Azure / OpenAI client over a mock HTTP transport, the provider factory, and URL checks."""

from __future__ import annotations

import json

import httpx
import pytest

from app.config import Settings
from app.llm.base import LLMCredentialsError, LLMError
from app.llm.openai_compat import OpenAICompatibleClient, api_base, check_base_url
from app.llm.spec import ModelSpec
from app.schemas import DocSummary

SECRET = "sk-test-SECRET-0123456789"


def _client(spec: ModelSpec, handler) -> OpenAICompatibleClient:
    return OpenAICompatibleClient(spec, token_budget=100_000, max_retries=1, backoff_base_s=0,
                                  transport=httpx.MockTransport(handler))


def _answer(content: str) -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": {"content": content}, "finish_reason": "stop"}],
                                     "usage": {"prompt_tokens": 7, "completion_tokens": 3}})


def test_self_hosted_vllm_call_shape() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return _answer('{"summary": "ok"}')

    spec = ModelSpec("openai_compatible", "Qwen2.5-32B-Instruct-AWQ", api_key="EMPTY",
                     base_url="http://192.168.0.100:8001/v1")
    llm = _client(spec, handler)
    assert llm.generate_json(agent="doc_summary", system="sys", prompt="p", schema=DocSummary).summary == "ok"

    req = seen[0]
    assert str(req.url) == "http://192.168.0.100:8001/v1/chat/completions"
    assert req.headers["authorization"] == "Bearer EMPTY"
    body = json.loads(req.content)
    assert body["model"] == "Qwen2.5-32B-Instruct-AWQ"
    assert body["response_format"]["type"] == "json_schema"
    assert "JSON Schema" in body["messages"][0]["content"]
    assert llm.usage.prompt_tokens == 7 and llm.usage.completion_tokens == 3


def test_response_format_steps_down_when_rejected() -> None:
    formats: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        fmt = json.loads(request.content).get("response_format", {}).get("type")
        formats.append(fmt)
        if fmt is not None:
            return httpx.Response(400, json={"error": {"message": f"response_format {fmt} is not supported"}})
        return _answer('{"summary": "plain"}')

    llm = _client(ModelSpec("openai_compatible", "m", base_url="http://localhost:8000"), handler)
    assert llm.generate_json(agent="doc_summary", system="", prompt="p", schema=DocSummary).summary == "plain"
    assert formats == ["json_schema", "json_object", None]
    # Remembered: the next call goes straight to the format that worked.
    llm.generate_json(agent="doc_summary", system="", prompt="p", schema=DocSummary)
    assert formats[-1] is None and len(formats) == 4


def test_azure_url_and_key_header() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return _answer('{"summary": "az"}')

    spec = ModelSpec("azure_openai", "gpt4o-mig", api_key=SECRET, base_url="https://acme.openai.azure.com/")
    _client(spec, handler).generate_json(agent="doc_summary", system="", prompt="p", schema=DocSummary)
    req = seen[0]
    assert str(req.url) == ("https://acme.openai.azure.com/openai/deployments/gpt4o-mig/chat/completions"
                            "?api-version=2024-10-21")
    assert req.headers["api-key"] == SECRET and "authorization" not in req.headers
    assert "model" not in json.loads(req.content)


def test_openai_default_url_and_no_temperature() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return _answer('{"summary": "o"}')

    _client(ModelSpec("openai", "gpt-4.1", api_key=SECRET), handler).generate_json(
        agent="doc_summary", system="", prompt="p", schema=DocSummary)
    assert str(seen[0].url) == "https://api.openai.com/v1/chat/completions"
    body = json.loads(seen[0].content)
    assert "temperature" not in body and body["response_format"] == {"type": "json_object"}


def test_errors_are_readable_and_never_contain_the_key() -> None:
    def unauthorized(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"message": f"bad key {SECRET}"}})

    with pytest.raises(LLMCredentialsError) as exc:
        _client(ModelSpec("openai", "gpt-4.1", api_key=SECRET), unauthorized).validate_credentials()
    assert "rejected" in str(exc.value) and SECRET not in str(exc.value)

    def missing(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "Qwen2.5-32B-Instruct-AWQ"}]})
        return httpx.Response(404, json={"detail": "model not found"})

    with pytest.raises(LLMCredentialsError) as exc:
        _client(ModelSpec("openai_compatible", "qwen-typo", base_url="http://10.0.0.5:8001/v1"), missing).validate_credentials()
    assert "Qwen2.5-32B-Instruct-AWQ" in str(exc.value)

    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    with pytest.raises(LLMError, match="Could not reach"):
        _client(ModelSpec("openai_compatible", "m", base_url="http://10.0.0.5:8001"), down).validate_credentials()


def test_server_error_is_retried() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(503) if calls["n"] == 1 else _answer('{"summary": "again"}')

    llm = _client(ModelSpec("openai_compatible", "m", base_url="http://h:1/v1"), handler)
    assert llm.generate_json(agent="doc_summary", system="", prompt="p", schema=DocSummary).summary == "again"
    assert calls["n"] == 2


def test_base_url_rules() -> None:
    assert api_base(ModelSpec("openai_compatible", "m", base_url="http://h:8000")) == "http://h:8000/v1"
    assert api_base(ModelSpec("openai_compatible", "m", base_url="http://h:8000/v1/chat/completions")) == "http://h:8000/v1"
    assert check_base_url(" http://192.168.0.100:8001/v1/ ") == "http://192.168.0.100:8001/v1"
    for bad in ("ftp://h", "192.168.0.100:8001", "http://user:pw@h/v1"):
        with pytest.raises(ValueError):
            check_base_url(bad)


def test_factory_picks_the_client_for_each_provider() -> None:
    from app.llm.gemini import GeminiClient
    from app.main import model_factory

    settings = Settings(_env_file=None)
    assert isinstance(model_factory(ModelSpec("openai_compatible", "m", base_url="http://h:1/v1"), settings),
                      OpenAICompatibleClient)
    assert isinstance(model_factory(ModelSpec("azure_openai", "d", api_key="k", base_url="https://a.openai.azure.com"),
                                    settings), OpenAICompatibleClient)
    try:
        client = model_factory(ModelSpec("gemini", "gemini-2.5-flash", api_key="k"), settings)
    except LLMError:
        pass  # google-genai not installed in this environment
    else:
        assert isinstance(client, GeminiClient)


def test_anthropic_without_sdk_gives_install_hint_or_builds() -> None:
    from app.llm.anthropic_client import AnthropicClient

    try:
        import anthropic  # noqa: F401
    except ImportError:
        with pytest.raises(LLMCredentialsError, match="pip install"):
            AnthropicClient(ModelSpec("anthropic", "claude-opus-5-5", api_key="k"), token_budget=1000)
    else:
        client = AnthropicClient(ModelSpec("anthropic", "claude-opus-5-5", api_key="k"), token_budget=1000)
        assert client.model == "claude-opus-5-5"

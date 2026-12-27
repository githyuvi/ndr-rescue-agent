"""Request shape and error mapping of each integrated model, with the real SDK over a mock transport.

No request leaves the process.
"""

import json

import anthropic
import httpx2
import openai
import pytest
from pydantic import SecretStr

from app.config import Settings
from app.core.errors import ConfigError
from app.llm.client import LlmClient
from app.llm.completion.claude_messages import claude_schema
from app.llm.registry import DEEPSEEK_FLASH, MODELS, build_provider
from app.llm.types import ProviderError
from app.understanding.schema import WIRE_SCHEMA

KEY = SecretStr("fake-key")


async def call(provider):
    return await provider.complete_json(system="SYS", user="USER", schema=WIRE_SCHEMA, timeout_s=5)


class Server:
    """A mock transport: answers with ``status`` and ``body``, or raises ``fail``."""

    def __init__(self, body=None, status: int = 200, fail: str | None = None) -> None:
        self.body, self.status, self.fail = body, status, fail
        self.requests: list[tuple[str, dict]] = []

    def transport(self, library):
        def handle(request):
            self.requests.append((str(request.url), json.loads(request.content)))
            if self.fail:
                raise getattr(library, self.fail)("boom", request=request)
            body = self.body if self.status == 200 else {"error": {"message": "SECRET", "code": self.status}}
            return library.Response(self.status, json=body)

        return library.MockTransport(handle)


# ----- DeepSeek -----


def chat(content='{"a":1}', finish="stop", choices=True) -> dict:
    choice = {"index": 0, "finish_reason": finish, "message": {"role": "assistant", "content": content}}
    return {
        "id": "r1",
        "object": "chat.completion",
        "created": 1,
        "model": "deepseek-flash",
        "choices": [choice] if choices else [],
        "usage": {
            "prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120,
            "prompt_cache_hit_tokens": 64, "prompt_cache_miss_tokens": 36,
        },  # fmt: skip
    }


def deepseek(server: Server) -> LlmClient:
    # openai 3 is built on httpx2
    client = openai.AsyncOpenAI(
        api_key="fake-key",
        base_url="https://api.deepseek.com",
        max_retries=0,
        http_client=httpx2.AsyncClient(transport=server.transport(httpx2)),
    )
    return LlmClient(DEEPSEEK_FLASH, KEY, client=client)


async def test_deepseek_request_and_result():
    server = Server(chat())
    result = await call(deepseek(server))
    url, body = server.requests[0]
    assert url == "https://api.deepseek.com/chat/completions"
    assert body == {
        "model": "deepseek-flash",
        "messages": [{"role": "system", "content": "SYS"}, {"role": "user", "content": "USER"}],
        "response_format": {"type": "json_object"},
        "max_tokens": 400,
        "temperature": 0,
        "thinking": {"type": "disabled"},  # DEV-008
    }
    assert (result.text, result.input_tokens, result.output_tokens, result.cache_read_tokens) == (
        '{"a":1}', 100, 20, 64,
    )  # fmt: skip
    assert result.request_id == "r1"


def test_deepseek_client_does_not_retry():
    provider = LlmClient(DEEPSEEK_FLASH, KEY)
    assert provider._client.max_retries == 0
    assert str(provider._client.base_url).startswith("https://api.deepseek.com")


STATUS_KINDS = [
    (400, "misconfigured"),
    (401, "misconfigured"),
    (402, "misconfigured"),
    (403, "misconfigured"),
    (404, "misconfigured"),
    (422, "misconfigured"),
    (408, "transient"),
    (429, "transient"),
    (500, "transient"),
    (503, "transient"),
]


@pytest.mark.parametrize(("status", "kind"), STATUS_KINDS)
async def test_deepseek_http_errors(status, kind):
    server = Server(status=status)
    with pytest.raises(ProviderError) as caught:
        await call(deepseek(server))
    assert caught.value.kind == kind and len(server.requests) == 1
    assert "SECRET" not in str(caught.value)


@pytest.mark.parametrize(("fail", "kind"), [("ReadTimeout", "timeout"), ("ConnectError", "transient")])
async def test_deepseek_network_errors(fail, kind):
    with pytest.raises(ProviderError) as caught:
        await call(deepseek(Server(fail=fail)))
    assert caught.value.kind == kind


@pytest.mark.parametrize(
    ("body", "kind"),
    [
        (chat(content="   "), "empty"),
        (chat(content=None), "empty"),
        (chat(finish="length"), "truncated"),
        (chat(finish="content_filter"), "refused"),
        (chat(finish="insufficient_system_resource"), "transient"),
    ],
)
async def test_deepseek_unusable_answers_keep_their_usage(body, kind):
    with pytest.raises(ProviderError) as caught:
        await call(deepseek(Server(body)))
    assert caught.value.kind == kind
    assert caught.value.usage.input_tokens == 100


async def test_deepseek_no_choices():
    with pytest.raises(ProviderError, match="empty"):
        await call(deepseek(Server(chat(choices=False))))


# ----- Claude -----


def message(text: str | None = '{"a":1}', stop: str = "end_turn") -> dict:
    content = [{"type": "thinking", "thinking": "", "signature": "s"}]
    content += [] if text is None else [{"type": "text", "text": text}]
    return {
        "id": "m1",
        "type": "message",
        "role": "assistant",
        "model": "claude-haiku-5-5",
        "content": content,
        "stop_reason": stop,
        "stop_sequence": None,
        "usage": {
            "input_tokens": 30, "output_tokens": 20,
            "cache_read_input_tokens": 60, "cache_creation_input_tokens": 10,
        },  # fmt: skip
    }


def claude(server: Server, model: str = "claude-haiku-5-5") -> LlmClient:
    client = anthropic.AsyncAnthropic(
        api_key="fake-key",
        base_url="https://api.anthropic.com",
        max_retries=0,
        http_client=httpx2.AsyncClient(transport=server.transport(httpx2)),
    )
    return LlmClient(MODELS[model], KEY, client=client)


async def test_claude_request_and_result():
    server = Server(message())
    result = await call(claude(server))
    url, body = server.requests[0]
    assert url == "https://api.anthropic.com/v1/messages"
    assert (body["model"], body["max_tokens"], body["thinking"]) == (
        "claude-haiku-5-5",
        400,
        {"type": "disabled"},
    )
    assert body["system"] == [{"type": "text", "text": "SYS", "cache_control": {"type": "ephemeral"}}]
    assert body["messages"] == [{"role": "user", "content": "USER"}]
    assert body["output_config"]["effort"] == "low"
    assert body["output_config"]["format"]["schema"] == claude_schema(WIRE_SCHEMA)
    assert not {"temperature", "top_p", "top_k"} & body.keys()
    assert (result.text, result.input_tokens, result.output_tokens) == ('{"a":1}', 100, 20)
    assert (result.cache_read_tokens, result.cache_write_tokens) == (60, 10)


@pytest.mark.parametrize(
    ("model", "api_model", "effort"),
    [
        ("claude-haiku-5-5-medium", "claude-haiku-5-5", "medium"),
        ("claude-haiku-5-5-high", "claude-haiku-5-5", "high"),
        ("claude-sonnet-5-6", "claude-sonnet-5-6", "low"),
    ],
)
async def test_claude_models_that_reason(model, api_model, effort):
    server = Server(message())
    await call(claude(server, model))
    _, body = server.requests[0]
    assert (body["model"], body["max_tokens"], body["output_config"]["effort"]) == (api_model, 2000, effort)
    assert "thinking" not in body  # adaptive is the default, and Sonnet 5.6 accepts nothing else


def test_claude_schema_writes_a_nullable_enum_as_two_branches():
    properties = claude_schema(WIRE_SCHEMA)["properties"]
    assert properties["slot"]["anyOf"][1] == {"type": "null"}
    assert None not in properties["slot"]["anyOf"][0]["enum"]
    assert properties["cal_day"] == WIRE_SCHEMA["properties"]["cal_day"]
    assert "enum" in WIRE_SCHEMA["properties"]["slot"]  # the shared schema is not changed


@pytest.mark.parametrize(("status", "kind"), [(400, "misconfigured"), (429, "transient"), (529, "transient")])
async def test_claude_http_errors(status, kind):
    with pytest.raises(ProviderError) as caught:
        await call(claude(Server(status=status)))
    assert caught.value.kind == kind and "SECRET" not in str(caught.value)


@pytest.mark.parametrize(
    ("body", "kind"),
    [
        (message(None, "refusal"), "refused"),
        (message('{"a":', "max_tokens"), "truncated"),
        (message("{}", "schema_enforcement_failed"), "truncated"),
        (message(None), "empty"),
    ],
)
async def test_claude_unusable_answers_keep_their_usage(body, kind):
    with pytest.raises(ProviderError) as caught:
        await call(claude(Server(body)))
    assert caught.value.kind == kind
    assert caught.value.usage.input_tokens == 100


# ----- OpenAI and Sarvam -----


def completion(content='{"a":1}', finish="stop", refusal=None, details=True) -> dict:
    said = {"role": "assistant", "content": content, "refusal": refusal}
    cached = {"cached_tokens": 64, "cache_write_tokens": 16} if details else None
    return {
        "id": "c1",
        "object": "chat.completion",
        "created": 1,
        "model": "gpt-6-luna",
        "choices": [{"index": 0, "finish_reason": finish, "message": said}],
        "usage": {
            "prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120,
            "prompt_tokens_details": cached,
        },  # fmt: skip
    }


def compatible(server: Server, model: str) -> LlmClient:
    spec = MODELS[model]
    client = openai.AsyncOpenAI(
        api_key="fake-key",
        base_url=spec.completion.base_url,
        max_retries=0,
        http_client=httpx2.AsyncClient(transport=server.transport(httpx2)),
    )
    return LlmClient(spec, KEY, client=client)


@pytest.mark.parametrize(
    ("model", "url", "extra"),
    [
        (
            "gpt-6-luna",
            "https://api.openai.com/v1/chat/completions",
            {"max_completion_tokens": 400, "temperature": 0, "reasoning_effort": "none"},
        ),
        (
            "sarvam-105b-conversations",
            "https://api.sarvam.ai/v2/chat/completions",
            {"max_tokens": 400, "temperature": 0},
        ),
    ],
)
async def test_openai_compatible_request_and_result(model, url, extra):
    server = Server(completion())
    result = await call(compatible(server, model))
    asked, body = server.requests[0]
    assert asked == url
    assert body == {
        "model": model,
        "messages": [{"role": "system", "content": "SYS"}, {"role": "user", "content": "USER"}],
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "answer", "strict": True, "schema": WIRE_SCHEMA},
        },
        **extra,
    }
    assert (result.input_tokens, result.cache_read_tokens, result.cache_write_tokens) == (100, 64, 16)


async def test_openai_compatible_usage_without_cache_details():
    result = await call(compatible(Server(completion(details=False)), "sarvam-105b-conversations"))
    assert (result.input_tokens, result.cache_read_tokens) == (100, 0)


@pytest.mark.parametrize(
    ("body", "kind"),
    [
        (completion(content=None, refusal="no"), "refused"),
        (completion(finish="content_filter"), "refused"),
        (completion(finish="length"), "truncated"),
        (completion(content=" "), "empty"),
    ],
)
async def test_openai_compatible_unusable_answers(body, kind):
    with pytest.raises(ProviderError) as caught:
        await call(compatible(Server(body), "gpt-6-luna"))
    assert caught.value.kind == kind


async def test_no_openai_quota_is_not_retried():
    server = Server({"error": {"message": "SECRET", "code": "insufficient_quota"}}, status=429)
    server.transport = lambda library: library.MockTransport(
        lambda request: library.Response(429, json=server.body)
    )
    with pytest.raises(ProviderError) as caught:
        await call(compatible(server, "gpt-6-luna"))
    assert caught.value.kind == "misconfigured"


@pytest.mark.parametrize("model", [m for m in MODELS if m != "deepseek-flash"])
def test_no_new_client_retries_or_reads_the_deepseek_key(model):
    spec = MODELS[model]
    assert spec.key_setting != "llm_api_key"
    assert LlmClient(spec, KEY)._client.max_retries == 0
    with pytest.raises(ConfigError, match=spec.key_setting.upper()):
        build_provider(Settings(_env_file=None, llm_model=model, llm_api_key="fake-key"))

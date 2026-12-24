"""Request shape and error mapping of each integrated model, with the real SDK over a mock transport.

No request leaves the process.
"""

import json

import httpx2
import openai
import pytest
from pydantic import SecretStr

from app.llm.client import LlmClient
from app.llm.registry import DEEPSEEK_FLASH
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

"""The error envelope and the eval routes, with a stub service: no database, no server."""

import httpx
import pytest

from app.api.app import create_app
from app.api.eval import NdrClosed, NdrNotFound, TmsFailed, TmsKeyRejected
from app.conversation.lease import ConversationBusy, ConversationNotFound
from app.db.errors import DatabaseUnavailable
from app.tms.errors import EvalSessionExpired

SECRET = "fake-grader-key-do-not-echo"
START = {"awb": "AWB1", "tms_api_key": SECRET}


class Stub:
    def __init__(self, error: Exception) -> None:
        self.error = error

    async def start(self, request):
        raise self.error

    async def message(self, conversation_id, request):
        raise self.error


def client(service) -> httpx.AsyncClient:
    app = create_app(None, eval_service=service)
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    return httpx.AsyncClient(transport=transport, base_url="http://test")


@pytest.mark.parametrize(
    ("error", "status", "code"),
    [
        (TmsKeyRejected("x"), 401, "TMS_KEY_REJECTED"),
        (TmsFailed("x"), 502, "TMS_UNAVAILABLE"),
        (NdrNotFound("x"), 404, "NDR_NOT_FOUND"),
        (NdrClosed("x"), 409, "NDR_CLOSED"),
        (ConversationNotFound("x"), 404, "CONVERSATION_NOT_FOUND"),
        (ConversationBusy("x"), 409, "CONVERSATION_BUSY"),
        (EvalSessionExpired("x"), 409, "EVAL_SESSION_EXPIRED"),
        (DatabaseUnavailable("x"), 503, "DB_UNAVAILABLE"),
        (RuntimeError("customer text"), 500, "INTERNAL"),
    ],
)
async def test_every_error_has_the_envelope(error, status, code) -> None:
    async with client(Stub(error)) as http:
        response = await http.post("/api/eval/conversations", json=START)
    assert response.status_code == status
    assert response.json()["error"]["code"] == code
    assert "customer text" not in response.text


@pytest.mark.parametrize(
    "body",
    [{}, {"awb": "AWB1"}, {"awb": "", "tms_api_key": SECRET}, {"awb": "x" * 41, "tms_api_key": SECRET}],
)
async def test_a_bad_body_is_a_400_that_echoes_nothing(body) -> None:
    async with client(Stub(RuntimeError())) as http:
        response = await http.post("/api/eval/conversations", json=body)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "BAD_REQUEST"
    assert SECRET not in response.text


async def test_with_the_flag_off_the_paths_are_a_plain_404() -> None:
    async with client(None) as http:
        for path in ("/api/eval/conversations", "/api/eval/conversations/C1/messages"):
            response = await http.post(path, json=START)
            assert response.status_code == 404
            assert response.json() == {"detail": "Not Found"}
        assert (await http.get("/healthz")).json() == {"status": "ok"}


@pytest.mark.parametrize(("api_docs", "status"), [(True, 200), (False, 404)])
async def test_api_docs_are_served_only_when_asked(api_docs, status) -> None:
    app = create_app(None, eval_service=None, api_docs=api_docs)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        for path in ("/docs", "/openapi.json"):
            assert (await http.get(path)).status_code == status

import asyncio
import json
import logging
import re
import sys
from datetime import datetime, timezone
from unittest.mock import Mock, patch

import httpx
import pytest
import structlog
from fastapi import FastAPI, Request
from fastapi.responses import Response
from fastapi.testclient import TestClient

from app.db import database
from app.main import app, request_id_middleware


@pytest.mark.parametrize("request_id", ["client_123-A", "a" * 64])
def test_valid_request_id_is_returned(request_id):
    response = TestClient(app).get("/health", headers={"X-Request-ID": request_id})

    assert response.status_code == 200
    assert response.headers["X-Request-ID"] == request_id


@pytest.mark.parametrize("request_id", [None, "", "a" * 65, "unsafe/value", "bad id"])
def test_invalid_or_missing_request_id_is_replaced(request_id):
    headers = {} if request_id is None else {"X-Request-ID": request_id}
    response = TestClient(app).get("/health", headers=headers)

    assert response.status_code == 200
    assert re.fullmatch(r"[0-9a-f]{32}", response.headers["X-Request-ID"])
    assert response.headers["X-Request-ID"] != request_id


@pytest.mark.parametrize("request_id", [None, "client_123-A", "invalid value"])
def test_request_id_is_in_rendered_json_log(request_id, monkeypatch, capfd):
    logger = logging.getLogger("netpulse")
    monkeypatch.setattr(logger, "handlers", [logging.StreamHandler(sys.stderr)])
    headers = {} if request_id is None else {"X-Request-ID": request_id}

    with TestClient(app) as client:
        response = client.get("/health", headers=headers)

    assert response.status_code == 200
    response_id = response.headers["X-Request-ID"]
    if request_id == "client_123-A":
        assert response_id == request_id
    else:
        assert re.fullmatch(r"[0-9a-f]{32}", response_id)
        assert response_id != request_id

    events = [json.loads(line) for line in capfd.readouterr().err.splitlines()]
    assert len(events) == 1
    event = events[0]
    assert event["event"] == "request_completed"
    assert event["level"] == "info"
    assert event["request_id"] == response_id
    timestamp = datetime.fromisoformat(event["timestamp"].replace("Z", "+00:00"))
    assert timestamp.utcoffset() == timezone.utc.utcoffset(timestamp)


def test_handled_errors_include_request_id():
    client = TestClient(app)
    headers = {"X-Request-ID": "request-404"}

    missing = client.get("/devices/missing", headers=headers)
    invalid = client.post("/devices", json={}, headers=headers)

    assert missing.status_code == 404
    assert invalid.status_code == 422
    assert missing.headers["X-Request-ID"] == "request-404"
    assert invalid.headers["X-Request-ID"] == "request-404"


def test_unhandled_error_includes_request_id_and_is_not_suppressed(monkeypatch):
    session = Mock()
    session.commit.side_effect = RuntimeError("commit failed")
    monkeypatch.setattr(database, "SessionLocal", lambda: session)
    headers = {"X-Request-ID": "failed-request"}

    response = TestClient(app, raise_server_exceptions=False).get(
        "/health", headers=headers
    )

    assert response.status_code == 500
    assert response.text == "Internal Server Error"
    assert response.headers["X-Request-ID"] == "failed-request"
    session.rollback.assert_called_once_with()
    with pytest.raises(RuntimeError, match="commit failed"):
        TestClient(app).get("/health", headers=headers)


def test_concurrent_requests_have_isolated_context():
    test_app = FastAPI()
    test_app.middleware("http")(request_id_middleware)

    @test_app.get("/")
    async def get_context():
        await asyncio.sleep(0)
        return structlog.contextvars.get_contextvars()

    async def run_requests():
        async with httpx.AsyncClient(app=test_app, base_url="http://test") as client:
            return await asyncio.gather(
                client.get("/", headers={"X-Request-ID": "first"}),
                client.get("/", headers={"X-Request-ID": "second"}),
            )

    responses = asyncio.run(run_requests())
    assert [response.json() for response in responses] == [
        {"request_id": "first"},
        {"request_id": "second"},
    ]
    assert [response.headers["X-Request-ID"] for response in responses] == [
        "first",
        "second",
    ]


def test_context_is_cleared_on_exception():
    async def run_request():
        request = Request({
            "type": "http",
            "method": "GET",
            "path": "/",
            "headers": [(b"x-request-id", b"valid-id")],
        })

        async def fail(_):
            assert structlog.contextvars.get_contextvars() == {"request_id": "valid-id"}
            raise RuntimeError("request failed")

        structlog.contextvars.bind_contextvars(stale="value")
        with pytest.raises(RuntimeError, match="request failed"):
            await request_id_middleware(request, fail)
        assert structlog.contextvars.get_contextvars() == {}

    asyncio.run(run_request())


def test_request_duration_is_reported_in_milliseconds(monkeypatch):
    logger = Mock()
    monkeypatch.setattr("app.main.request_logger", logger)

    async def run_request():
        request = Request({
            "type": "http",
            "method": "GET",
            "path": "/test",
            "headers": [(b"x-request-id", b"duration-test")],
        })

        async def respond(_):
            return Response(status_code=204)

        with patch("app.main.time.perf_counter", side_effect=[10.0, 10.125]):
            await request_id_middleware(request, respond)

    asyncio.run(run_request())
    logger.info.assert_called_once_with(
        "request_completed",
        method="GET",
        path="/[redacted]",
        status_code=204,
        duration_ms=125.0,
    )

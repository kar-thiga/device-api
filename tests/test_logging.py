import json
import logging
from datetime import datetime, timezone
from io import StringIO

import structlog
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import events as device_events
from app.db import database
from app.db.models import DeviceRow
from app.logging_config import configure_logging, redact_sensitive_fields
from app.main import app


def test_logging_configuration_is_idempotent():
    logger = logging.getLogger("netpulse")
    uvicorn_logger = logging.getLogger("uvicorn")
    original_uvicorn_handlers = list(uvicorn_logger.handlers)

    configure_logging()
    handlers = list(logger.handlers)
    configure_logging()

    assert logger.level == logging.INFO
    assert logger.handlers == handlers
    assert uvicorn_logger.handlers == original_uvicorn_handlers


def test_sensitive_fields_are_redacted_in_isolated_json_logging():
    output = StringIO()
    logger = structlog.wrap_logger(
        structlog.PrintLogger(file=output),
        processors=[redact_sensitive_fields, structlog.processors.JSONRenderer()],
        wrapper_class=structlog.BoundLogger,
    )
    logger.info(
        "redaction_demo",
        token="DEMO-DO-NOT-USE",
        device_id="RTRTEST",
        Password="demo",
        TOKEN="demo",
        Api_Key="demo",
        AUTHORIZATION="demo",
        Secret="demo",
        token_count=1,
        my_password="safe-value",
    )

    event = json.loads(output.getvalue())
    assert event == {
        "event": "redaction_demo",
        "token": "***",
        "device_id": "RTRTEST",
        "Password": "***",
        "TOKEN": "***",
        "Api_Key": "***",
        "AUTHORIZATION": "***",
        "Secret": "***",
        "token_count": 1,
        "my_password": "safe-value",
    }
    assert "DEMO-DO-NOT-USE" not in output.getvalue()


def test_redaction_processor_is_configured_before_json_renderer():
    configure_logging()
    processors = structlog.get_config()["processors"]
    assert processors.index(redact_sensitive_fields) < next(
        index for index, processor in enumerate(processors)
        if isinstance(processor, structlog.processors.JSONRenderer)
    )


def test_registration_and_missing_device_log_only_safe_data(caplog):
    with TestClient(app) as client:
        app_logger = logging.getLogger("netpulse")
        app_logger.addHandler(caplog.handler)
        try:
            response = client.post(
                "/devices",
                json={
                    "name": "sensitive-device-name",
                    "device_type": "router",
                    "ip_address": "192.168.1.1",
                },
            )
            device_id = response.json()["device_id"]
            missing_id = "00000000-0000-4000-8000-000000000001"
            missing = client.get("/devices/" + missing_id)
            unsafe = client.get("/devices/secret-token-value")
        finally:
            app_logger.removeHandler(caplog.handler)

    assert response.status_code == 201
    assert missing.status_code == 404
    assert unsafe.status_code == 404
    records = [record for record in caplog.records if record.name == "netpulse.devices"]
    events = [json.loads(record.getMessage()) for record in records]
    assert [(event["event"], event["level"], event["device_id"]) for event in events] == [
        ("device_registration_requested", "info", device_id),
        ("device_registered", "info", device_id),
        ("device_domain_error", "warning", missing_id),
        ("device_domain_error", "warning", None),
    ]
    for event in events:
        expected = {"event", "level", "timestamp", "device_id", "request_id"}
        if event["event"] == "device_domain_error":
            expected.add("error_type")
            assert event["error_type"] == "DeviceNotFoundError"
        assert set(event) == expected
        assert event["request_id"]
        timestamp = datetime.fromisoformat(event["timestamp"].replace("Z", "+00:00"))
        assert timestamp.utcoffset() == timezone.utc.utcoffset(timestamp)


def test_context_secrets_do_not_enter_event_json(caplog):
    configure_logging()
    app_logger = logging.getLogger("netpulse")
    app_logger.addHandler(caplog.handler)
    structlog.contextvars.bind_contextvars(token="secret-token-value")
    try:
        structlog.get_logger("netpulse.devices").info(
            "device_registered",
            device_id="secret-device-id",
        )
    finally:
        structlog.contextvars.clear_contextvars()
        app_logger.removeHandler(caplog.handler)

    record = [r for r in caplog.records if r.name == "netpulse.devices"][-1]
    assert "secret-token-value" not in record.getMessage()
    assert "secret-device-id" not in record.getMessage()
    assert json.loads(record.getMessage())["device_id"] is None
    assert set(json.loads(record.getMessage())) == {
        "event", "level", "timestamp", "device_id", "request_id"
    }


def test_repeated_configuration_emits_one_json_line(monkeypatch):
    output = StringIO()
    app_logger = logging.getLogger("netpulse")
    monkeypatch.setattr(app_logger, "handlers", [logging.StreamHandler(output)])

    configure_logging()
    configure_logging()
    structlog.get_logger("netpulse.devices").info("device_registered", device_id=None)

    lines = output.getvalue().splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0])["event"] == "device_registered"


def test_failed_registration_commit_does_not_log_success(monkeypatch, caplog):
    session_factory = database.SessionLocal

    class FailingCommitSession(Session):
        def commit(self):
            raise RuntimeError("commit failed")

    monkeypatch.setattr(
        database,
        "SessionLocal",
        lambda: FailingCommitSession(bind=session_factory.kw["bind"]),
    )
    with TestClient(app, raise_server_exceptions=False) as client:
        app_logger = logging.getLogger("netpulse")
        app_logger.addHandler(caplog.handler)
        try:
            response = client.post(
                "/devices",
                json={
                    "name": "Edge Router",
                    "device_type": "router",
                    "ip_address": "192.168.1.1",
                },
            )
        finally:
            app_logger.removeHandler(caplog.handler)

    assert response.status_code == 500
    assert not [
        record for record in caplog.records
        if record.name == "netpulse.devices" and "device_registered" in record.getMessage()
    ]
    with session_factory() as session:
        assert session.scalars(select(DeviceRow)).all() == []


def test_workflow_events_use_request_context_and_only_log_transitions(caplog):
    with TestClient(app) as client:
        app_logger = logging.getLogger("netpulse")
        app_logger.addHandler(caplog.handler)
        try:
            created = client.post(
                "/devices",
                headers={"X-Request-ID": "registration-1"},
                json={
                    "name": "Edge Router",
                    "device_type": "router",
                    "ip_address": "192.168.1.1",
                },
            )
            device_id = created.json()["device_id"]
            down = client.patch(
                f"/devices/{device_id}/status",
                headers={"X-Request-ID": "offline-1"},
                json={"status": "offline"},
            )
            repeated = client.patch(
                f"/devices/{device_id}/status",
                headers={"X-Request-ID": "offline-repeat"},
                json={"status": "offline"},
            )
            up = client.patch(
                f"/devices/{device_id}/status",
                headers={"X-Request-ID": "online-1"},
                json={"status": "online"},
            )
        finally:
            app_logger.removeHandler(caplog.handler)

    assert [created.status_code, down.status_code, repeated.status_code, up.status_code] == [
        201, 200, 200, 200
    ]
    events = [
        json.loads(record.getMessage())
        for record in caplog.records
        if record.name == "netpulse.devices"
    ]
    assert [(event["event"], event["request_id"], event["device_id"]) for event in events] == [
        ("device_registration_requested", "registration-1", device_id),
        ("device_registered", "registration-1", device_id),
        ("device_status_changed", "offline-1", device_id),
        ("offline_alert_created", "offline-1", device_id),
        ("device_status_changed", "online-1", device_id),
    ]


def test_rolled_back_transition_does_not_log_success(monkeypatch, caplog):
    with TestClient(app, raise_server_exceptions=False) as client:
        app_logger = logging.getLogger("netpulse")
        app_logger.addHandler(caplog.handler)
        try:
            created = client.post(
                "/devices",
                json={
                    "name": "Edge Router",
                    "device_type": "router",
                    "ip_address": "192.168.1.1",
                },
            )
            device_id = created.json()["device_id"]
            caplog.clear()
            create_alert = device_events.create_offline_alert

            def fail_after_alert(repository, alert_device_id):
                create_alert(repository, alert_device_id)
                raise RuntimeError("alert transaction failed")

            monkeypatch.setattr(device_events, "create_offline_alert", fail_after_alert)
            response = client.patch(
                f"/devices/{device_id}/status",
                headers={"X-Request-ID": "failed-transition"},
                json={"status": "offline"},
            )
        finally:
            app_logger.removeHandler(caplog.handler)

    assert response.status_code == 500
    assert not [
        record for record in caplog.records if record.name == "netpulse.devices"
    ]


def test_request_and_domain_logs_are_safe_and_emitted_once(monkeypatch, caplog):
    fixed_id = "00000000-0000-4000-8000-000000000001"
    monkeypatch.setattr("app.routes.devices.uuid4", lambda: fixed_id)
    with TestClient(app) as client:
        app_logger = logging.getLogger("netpulse")
        app_logger.addHandler(caplog.handler)
        try:
            health = client.get(
                "/health?token=secret-query",
                headers={"X-Request-ID": "health-request"},
            )
            missing = client.get(
                "/devices/secret-path?token=secret-query",
                headers={"X-Request-ID": "missing-request"},
            )
            payload = {
                "name": "secret-body",
                "device_type": "router",
                "ip_address": "192.168.1.1",
            }
            created = client.post(
                "/devices?token=secret-query",
                headers={"X-Request-ID": "create-request"},
                json=payload,
            )
            duplicate = client.post(
                "/devices?token=secret-query",
                headers={"X-Request-ID": "duplicate-request"},
                json=payload,
            )
            invalid = client.post(
                "/devices",
                headers={"X-Request-ID": "invalid-request"},
                json={},
            )
            unmatched = client.get(
                "/secret-path?token=secret-query",
                headers={"X-Request-ID": "unmatched-request"},
            )
        finally:
            app_logger.removeHandler(caplog.handler)

    assert [r.status_code for r in (health, missing, created, duplicate, invalid, unmatched)] == [
        200, 404, 201, 409, 422, 404
    ]
    records = [
        json.loads(record.getMessage())
        for record in caplog.records
        if record.name.startswith("netpulse.")
    ]
    completed = [event for event in records if event["event"] == "request_completed"]
    assert [(event["request_id"], event["method"], event["path"], event["status_code"])
            for event in completed] == [
        ("health-request", "GET", "/health", 200),
        ("missing-request", "GET", "/devices/{device_id}", 404),
        ("create-request", "POST", "/devices", 201),
        ("duplicate-request", "POST", "/devices", 409),
        ("invalid-request", "POST", "/devices", 422),
        ("unmatched-request", "GET", "/[redacted]", 404),
    ]
    assert all(isinstance(event["duration_ms"], (int, float))
               and event["duration_ms"] >= 0 for event in completed)
    warnings = [event for event in records if event["level"] == "warning"]
    assert [(event["event"], event["request_id"], event["error_type"], event["device_id"])
            for event in warnings] == [
        ("device_domain_error", "missing-request", "DeviceNotFoundError", None),
        ("device_domain_error", "duplicate-request", "DeviceAlreadyExistsError", fixed_id),
    ]
    assert "secret-" not in json.dumps(records)


def test_unexpected_error_logs_safe_trace_and_one_completion(monkeypatch, caplog):
    session_factory = database.SessionLocal

    class FailingCommitSession(Session):
        def commit(self):
            raise RuntimeError("secret-password postgres://user:secret@host/db")

    monkeypatch.setattr(
        database,
        "SessionLocal",
        lambda: FailingCommitSession(bind=session_factory.kw["bind"]),
    )
    with TestClient(app, raise_server_exceptions=False) as client:
        app_logger = logging.getLogger("netpulse")
        app_logger.addHandler(caplog.handler)
        try:
            response = client.get(
                "/health?token=secret-query",
                headers={"X-Request-ID": "failure-request"},
            )
        finally:
            app_logger.removeHandler(caplog.handler)

    assert response.status_code == 500
    error_records = [
        record for record in caplog.records
        if record.name == "netpulse.requests" and record.levelno == logging.ERROR
    ]
    assert len(error_records) == 1
    assert error_records[0].exc_info is None
    records = [
        json.loads(record.getMessage())
        for record in caplog.records
        if record.name == "netpulse.requests"
    ]
    assert [event["event"] for event in records] == ["request_failed", "request_completed"]
    failure, completion = records
    assert failure["level"] == "error"
    assert failure["error_type"] == "RuntimeError"
    assert failure["stack_trace"]
    assert all(set(frame) == {"function", "line"} for frame in failure["stack_trace"])
    assert completion["status_code"] == 500
    assert completion["path"] == "/health"
    assert all(event["request_id"] == "failure-request" for event in records)
    assert "secret" not in json.dumps(records)

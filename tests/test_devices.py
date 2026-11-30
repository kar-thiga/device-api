from datetime import timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.db import database
from app.db.models import AlertRow, DeviceRow
from app.main import app
from app.models import AlertResponse, DeviceResponse
from app.repositories.device_repository import InMemoryDeviceRepository
from app.services.device_service import (
    DeviceAlreadyExistsError,
    DeviceNotFoundError,
    DeviceService,
)
from app import events

client = TestClient(app)


def test_device_lifecycle():
    created = client.post(
        "/devices",
        json={
            "name": "Edge Router",
            "device_type": "router",
            "ip_address": "192.168.1.1",
        },
    )
    assert created.status_code == 201
    device = created.json()
    assert device["status"] == "online"
    assert device["device_id"]
    assert device["ip_address"] == "192.168.1.1"
    assert client.get("/devices").json() == [device]

    fetched = client.get("/devices/" + device["device_id"])
    assert fetched.status_code == 200
    assert fetched.json() == device

    updated = client.patch(
        "/devices/" + device["device_id"] + "/status",
        json={"status": "offline"},
    )
    assert updated.status_code == 200
    assert updated.json()["status"] == "offline"

    missing = client.get("/devices/missing-device")
    assert missing.status_code == 404
    assert missing.json() == {"detail": "Device not found"}
    assert client.get("/devices").json() == [updated.json()]


def test_offline_transition_persists_one_alert_across_requests():
    payload = {
        "name": "Edge Router",
        "device_type": "router",
        "ip_address": "192.168.1.1",
    }
    offline = client.post("/devices", json={**payload, "status": "offline"})
    assert offline.status_code == 201
    assert client.get("/alerts").json() == []
    assert client.patch(
        "/devices/" + offline.json()["device_id"] + "/status",
        json={"status": "offline"},
    ).status_code == 200
    assert client.get("/alerts").json() == []

    created = client.post("/devices", json=payload)
    device_id = created.json()["device_id"]
    for _ in range(2):
        response = client.patch(
            "/devices/" + device_id + "/status",
            json={"status": "offline"},
        )
        assert response.status_code == 200

    alerts = client.get("/alerts")
    assert alerts.status_code == 200
    assert len(alerts.json()) == 1
    assert alerts.json()[0]["device_id"] == device_id
    assert client.get("/devices/" + device_id).json()["status"] == "offline"
    with database.SessionLocal() as session:
        persisted_alerts = session.scalars(select(AlertRow)).all()
        assert len(persisted_alerts) == 1
        assert persisted_alerts[0].device_id == device_id
        assert session.get(DeviceRow, device_id).status == "offline"


def test_device_request_uses_one_session(monkeypatch):
    session_factory = database.SessionLocal
    sessions = []

    def create_session():
        session = session_factory()
        sessions.append(session)
        return session

    monkeypatch.setattr(database, "SessionLocal", create_session)

    assert client.get("/devices").status_code == 200
    assert len(sessions) == 1


def test_staged_status_and_alert_roll_back_together_on_failure(monkeypatch):
    created = client.post(
        "/devices",
        json={
            "name": "Edge Router",
            "device_type": "router",
            "ip_address": "192.168.1.1",
        },
    )
    device_id = created.json()["device_id"]
    create_alert = events.create_offline_alert
    staged = []

    def fail_alert(repository, device_id):
        create_alert(repository, device_id)
        repository.session.flush()
        device = repository.session.get(DeviceRow, device_id)
        alerts = repository.session.scalars(select(AlertRow)).all()
        staged.append((device.status, len(alerts)))
        raise RuntimeError("failure after staging status and alert")

    monkeypatch.setattr(events, "create_offline_alert", fail_alert)
    response = TestClient(app, raise_server_exceptions=False).patch(
        "/devices/" + device_id + "/status",
        json={"status": "offline"},
    )

    assert response.status_code == 500
    assert staged == [("offline", 1)]
    with database.SessionLocal() as session:
        assert session.get(DeviceRow, device_id).status == "online"
        assert session.scalars(select(AlertRow)).all() == []


def test_device_summary_counts_statuses_and_sorts_unique_types():
    devices = [
        {
            "name": "Primary Router",
            "device_type": "router",
            "ip_address": "192.168.1.1",
        },
        {
            "name": "Backup Router",
            "device_type": "router",
            "ip_address": "192.168.1.2",
            "status": "offline",
        },
        {
            "name": "Application Server",
            "device_type": "server",
            "ip_address": "192.168.1.3",
        },
    ]
    for device in devices:
        assert client.post("/devices", json=device).status_code == 201

    response = client.get("/devices/summary")

    assert response.status_code == 200
    assert response.json() == {
        "total_devices": 3,
        "online_count": 2,
        "offline_count": 1,
        "device_types": ["router", "server"],
    }


def test_device_probe_is_simulated_and_does_not_change_device_or_alerts():
    created = client.post(
        "/devices",
        json={
            "name": "Edge Router",
            "device_type": "router",
            "ip_address": "192.168.1.1",
        },
    )
    device_id = created.json()["device_id"]

    response = client.get("/devices/" + device_id + "/probe")

    assert response.status_code == 200
    assert response.json() == {
        "device_id": device_id,
        "reachable": True,
        "simulated": True,
    }
    assert client.get("/devices/" + device_id).json()["status"] == "online"
    assert client.get("/alerts").json() == []


def test_device_probe_uses_not_found_domain_error():
    response = client.get("/devices/missing-device/probe")

    assert response.status_code == 404
    assert response.json() == {"detail": "Device not found"}


def test_create_rejects_invalid_status():
    response = client.post(
        "/devices",
        json={
            "name": "Edge Router",
            "device_type": "router",
            "ip_address": "192.168.1.1",
            "status": "unknown",
        },
    )
    assert response.status_code == 422


@pytest.mark.parametrize("ip_address", ["not-an-ip", "2001:db8::1", "256.1.1.1"])
def test_create_rejects_invalid_ipv4(ip_address):
    response = client.post(
        "/devices",
        json={
            "name": "Edge Router",
            "device_type": "router",
            "ip_address": ip_address,
        },
    )
    assert response.status_code == 422


def test_create_rejects_unsupported_device_type():
    response = client.post(
        "/devices",
        json={
            "name": "Edge Router",
            "device_type": "firewall",
            "ip_address": "192.168.1.1",
        },
    )
    assert response.status_code == 422


def test_repository_returns_copies_and_keeps_alerts_in_memory():
    repository = InMemoryDeviceRepository()
    device = DeviceResponse(
        device_id="device-1",
        name="Edge Router",
        device_type="router",
        ip_address="192.168.1.1",
        status="online",
    )
    repository.add_device(device)
    device.name = "Changed input object"
    assert repository.get_device("device-1").name == "Edge Router"

    returned = repository.get_device("device-1")
    returned.name = "Changed outside repository"
    assert repository.get_device("device-1").name == "Edge Router"
    assert repository.list_devices()[0].name == "Edge Router"

    alert = AlertResponse(
        device_id="device-1",
        message="Device went offline",
        timestamp="2026-11-30T00:00:00",
    )
    repository.save_alert(alert)
    alert.message = "Changed input object"
    assert repository.list_alerts()[0].message == "Device went offline"

    listed_alerts = repository.list_alerts()
    listed_alerts[0].message = "Changed outside repository"
    assert repository.list_alerts()[0].message == "Device went offline"


def test_service_register_rejects_duplicate_device_ids():
    service = DeviceService(InMemoryDeviceRepository())
    device = DeviceResponse(
        device_id="device-1",
        name="Edge Router",
        device_type="router",
        ip_address="192.168.1.1",
        status="online",
    )
    service.register(device)

    with pytest.raises(DeviceAlreadyExistsError):
        service.register(device)


def test_routes_map_duplicate_registration_to_conflict(monkeypatch):
    monkeypatch.setattr("app.routes.devices.uuid4", lambda: "fixed-device-id")
    payload = {
        "name": "Edge Router",
        "device_type": "router",
        "ip_address": "192.168.1.1",
    }

    assert client.post("/devices", json=payload).status_code == 201
    duplicate = client.post("/devices", json=payload)
    assert duplicate.status_code == 409
    assert duplicate.json() == {"detail": "Device already exists"}


def test_status_update_of_missing_device_returns_not_found_detail():
    response = client.patch(
        "/devices/missing-device/status",
        json={"status": "offline"},
    )

    assert response.status_code == 404
    assert response.json() == {"detail": "Device not found"}


def test_health_endpoint_returns_ok():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_openapi_documents_examples_and_error_responses():
    schema = client.get("/openapi.json").json()
    components = schema["components"]["schemas"]
    assert set(components["DeviceCreate"]["properties"]) == {
        "name",
        "device_type",
        "ip_address",
        "status",
    }
    assert components["DeviceCreate"]["example"]["ip_address"] == "192.168.1.1"
    assert components["StatusUpdate"]["example"] == {"status": "offline"}

    paths = schema["paths"]
    assert "201" in paths["/devices"]["post"]["responses"]
    assert "409" in paths["/devices"]["post"]["responses"]
    assert "200" in paths["/devices/{device_id}"]["get"]["responses"]
    assert "404" in paths["/devices/{device_id}"]["get"]["responses"]
    assert "200" in paths["/devices/{device_id}/status"]["patch"]["responses"]
    assert "404" in paths["/devices/{device_id}/status"]["patch"]["responses"]


def test_service_missing_device_raises_domain_error():
    service = DeviceService(InMemoryDeviceRepository())

    with pytest.raises(DeviceNotFoundError):
        service.get("missing")
    with pytest.raises(DeviceNotFoundError):
        service.update_status("missing", "offline")


def test_service_calls_alert_creation_only_for_online_to_offline_transition(monkeypatch):
    service = DeviceService(InMemoryDeviceRepository())
    calls = []
    monkeypatch.setattr(
        events,
        "create_offline_alert",
        lambda repository, device_id: calls.append((repository, device_id)),
    )

    initially_offline = DeviceResponse(
        device_id="offline-device",
        name="Offline Device",
        device_type="server",
        ip_address="192.168.1.2",
        status="offline",
    )
    service.register(initially_offline)
    service.update_status("offline-device", "offline")
    assert calls == []

    online = initially_offline.copy(
        update={"device_id": "online-device", "status": "online"}
    )
    service.register(online)
    service.update_status("online-device", "online")
    assert calls == []
    service.update_status("online-device", "offline")
    service.update_status("online-device", "offline")

    assert calls == [(service.repository, "online-device")]


def test_offline_alert_is_recorded_only_on_online_to_offline_transition():
    repository = InMemoryDeviceRepository()
    service = DeviceService(repository)
    offline = DeviceResponse(
        device_id="offline-device",
        name="Offline Device",
        device_type="server",
        ip_address="192.168.1.2",
        status="offline",
    )
    service.register(offline)
    service.update_status("offline-device", "offline")
    assert repository.list_alerts() == []

    online = offline.copy(
        update={"device_id": "online-device", "status": "online"}
    )
    service.register(online)
    service.update_status("online-device", "offline")
    service.update_status("online-device", "offline")

    alerts = repository.list_alerts()
    assert len(alerts) == 1
    assert alerts[0].device_id == "online-device"
    assert alerts[0].message == "Device online-device went offline."
    assert alerts[0].timestamp.tzinfo == timezone.utc

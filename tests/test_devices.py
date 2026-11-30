from datetime import timezone

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.models import AlertResponse, DeviceResponse
from app.repositories.device_repository import InMemoryDeviceRepository
from app.routes.devices import device_service
from app.services.device_service import (
    DeviceAlreadyExistsError,
    DeviceNotFoundError,
    DeviceService,
)
from app import events

client = TestClient(app)


@pytest.fixture(autouse=True)
def reset_repository():
    device_service.repository = InMemoryDeviceRepository()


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

    device_service.repository.delete_device(device["device_id"])
    assert client.get("/devices/" + device["device_id"]).status_code == 404
    assert client.get("/devices").json() == []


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

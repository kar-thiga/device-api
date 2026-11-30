import pytest

from app.models import DeviceResponse, DeviceStatus, DeviceType
from app.repositories.device_repository import InMemoryDeviceRepository
from app.services.device_service import (
    DeviceAlreadyExistsError,
    DeviceNotFoundError,
    DeviceService,
)


@pytest.fixture
def service_and_repository():
    repository = InMemoryDeviceRepository()
    return DeviceService(repository), repository


def make_device(
    device_id: str = "device-1",
    status: DeviceStatus = "online",
    device_type: DeviceType = "router",
) -> DeviceResponse:
    return DeviceResponse(
        device_id=device_id,
        name="Core Router",
        device_type=device_type,
        ip_address="192.168.1.1",
        status=status,
    )


def test_register_stores_and_returns_device(service_and_repository):
    service, repository = service_and_repository
    device = make_device()

    registered = service.register(device)

    assert registered == device
    assert service.get(device.device_id) == device
    assert repository.get_device(device.device_id) == device
    assert service.list() == [device]


def test_register_raises_for_duplicate_id(service_and_repository):
    service, _ = service_and_repository
    device = make_device()
    service.register(device)

    with pytest.raises(DeviceAlreadyExistsError):
        service.register(device)


def test_get_and_update_raise_for_missing_device(service_and_repository):
    service, _ = service_and_repository

    with pytest.raises(DeviceNotFoundError):
        service.get("missing-device")
    with pytest.raises(DeviceNotFoundError):
        service.update_status("missing-device", "offline")


def test_empty_device_summary(service_and_repository):
    service, _ = service_and_repository

    summary = service.get_device_summary()

    assert summary.dict() == {
        "total_devices": 0,
        "online_count": 0,
        "offline_count": 0,
        "device_types": [],
    }


def test_populated_summary_counts_devices_and_sorts_unique_types(
    service_and_repository,
):
    service, _ = service_and_repository
    service.register(make_device("router-online", "online", "router"))
    service.register(make_device("router-offline", "offline", "router"))
    service.register(make_device("server-online", "online", "server"))
    service.register(make_device("switch-offline", "offline", "switch"))

    summary = service.get_device_summary()

    assert summary.dict() == {
        "total_devices": 4,
        "online_count": 2,
        "offline_count": 2,
        "device_types": ["router", "server", "switch"],
    }


def test_initial_offline_registration_does_not_create_alert(service_and_repository):
    service, repository = service_and_repository

    service.register(make_device(status="offline"))

    assert repository.list_alerts() == []


def test_online_to_offline_and_repeated_offline_create_one_alert(
    service_and_repository,
):
    service, repository = service_and_repository
    service.register(make_device())

    updated = service.update_status("device-1", "offline")
    assert updated.status == "offline"
    assert len(repository.list_alerts()) == 1

    service.update_status("device-1", "offline")
    assert len(repository.list_alerts()) == 1

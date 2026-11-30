from typing import List, Optional

from app import events
from app.events import DeviceEvent, DeviceEventType, publish
from app.models import DeviceResponse, DeviceStatus, DeviceSummary
from app.repositories.contracts import DeviceRepository
from app.repositories.device_repository import InMemoryDeviceRepository


class DeviceAlreadyExistsError(LookupError):
    pass


class DeviceNotFoundError(LookupError):
    pass


class DeviceService:
    def __init__(self, repository: Optional[DeviceRepository] = None) -> None:
        self.repository = repository or InMemoryDeviceRepository()

    def register(self, device: DeviceResponse) -> DeviceResponse:
        if self.repository.get_device(device.device_id) is not None:
            raise DeviceAlreadyExistsError("Device already exists")
        self.repository.add_device(device)
        publish(DeviceEvent(DeviceEventType.CREATED, device.device_id))
        return device.copy(deep=True)

    def list(self) -> List[DeviceResponse]:
        return self.repository.list_devices()

    def get_device_summary(self) -> DeviceSummary:
        devices = self.repository.list_devices()
        status_counts = {"online": 0, "offline": 0}
        device_types = set()

        for device in devices:
            status_counts[device.status] += 1
            device_types.add(device.device_type)

        return DeviceSummary(
            total_devices=len(devices),
            online_count=status_counts["online"],
            offline_count=status_counts["offline"],
            device_types=sorted(device_types),
        )

    def get_device(self, device_id: str) -> DeviceResponse:
        device = self.repository.get_device(device_id)
        if device is None:
            raise DeviceNotFoundError("Device not found")
        return device

    def get(self, device_id: str) -> DeviceResponse:
        return self.get_device(device_id)

    def update_status(self, device_id: str, status: DeviceStatus) -> DeviceResponse:
        current = self.repository.get_device(device_id)
        if current is None:
            raise DeviceNotFoundError("Device not found")
        updated = self.repository.update_status(device_id, status)
        if updated is None:
            raise DeviceNotFoundError("Device not found")
        if current.status == "online" and status == "offline":
            events.create_offline_alert(self.repository, device_id)
        publish(DeviceEvent(DeviceEventType.UPDATED, updated.device_id))
        return updated

    def delete_device(self, device_id: str) -> None:
        self.get_device(device_id)
        self.repository.delete_device(device_id)
        publish(DeviceEvent(DeviceEventType.DELETED, device_id))

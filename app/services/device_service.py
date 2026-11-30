from typing import List, Optional

from app import events
from app.events import DeviceEvent, DeviceEventType, publish
from app.models import DeviceResponse, DeviceStatus
from app.repositories.device_repository import DeviceRepository, InMemoryDeviceRepository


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

    def get(self, device_id: str) -> DeviceResponse:
        device = self.repository.get_device(device_id)
        if device is None:
            raise DeviceNotFoundError("Device not found")
        return device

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
        self.get(device_id)
        self.repository.delete_device(device_id)
        publish(DeviceEvent(DeviceEventType.DELETED, device_id))

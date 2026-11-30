from typing import Dict, List, Optional, Protocol

from app.models import AlertResponse, DeviceResponse, DeviceStatus


class DeviceRepository(Protocol):
    def add_device(self, device: DeviceResponse) -> None:
        ...

    def list_devices(self) -> List[DeviceResponse]:
        ...

    def get_device(self, device_id: str) -> Optional[DeviceResponse]:
        ...

    def update_status(
        self,
        device_id: str,
        status: DeviceStatus,
    ) -> Optional[DeviceResponse]:
        ...

    def save_alert(self, alert: AlertResponse) -> None:
        ...

    def list_alerts(self) -> List[AlertResponse]:
        ...

    def delete_device(self, device_id: str) -> None:
        ...


class InMemoryDeviceRepository:
    def __init__(self) -> None:
        self._devices: Dict[str, DeviceResponse] = {}
        self._alerts: List[AlertResponse] = []

    def add_device(self, device: DeviceResponse) -> None:
        self._devices[device.device_id] = device.copy(deep=True)

    def list_devices(self) -> List[DeviceResponse]:
        return [device.copy(deep=True) for device in self._devices.values()]

    def get_device(self, device_id: str) -> Optional[DeviceResponse]:
        device = self._devices.get(device_id)
        return device.copy(deep=True) if device is not None else None

    def update_status(
        self,
        device_id: str,
        status: DeviceStatus,
    ) -> Optional[DeviceResponse]:
        device = self._devices.get(device_id)
        if device is None:
            return None
        updated = device.copy(update={"status": status}, deep=True)
        self._devices[device_id] = updated
        return updated.copy(deep=True)

    def save_alert(self, alert: AlertResponse) -> None:
        self._alerts.append(alert.copy(deep=True))

    def list_alerts(self) -> List[AlertResponse]:
        return [alert.copy(deep=True) for alert in self._alerts]

    def delete_device(self, device_id: str) -> None:
        del self._devices[device_id]

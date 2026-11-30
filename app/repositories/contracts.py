from typing import List, Optional, Protocol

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

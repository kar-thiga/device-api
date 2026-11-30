from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Callable, List

from app.models import AlertResponse
from app.repositories.device_repository import DeviceRepository


class DeviceEventType(str, Enum):
    CREATED = "device.created"
    UPDATED = "device.updated"
    DELETED = "device.deleted"


@dataclass(frozen=True)
class DeviceEvent:
    event_type: DeviceEventType
    device_id: str


EventHandler = Callable[[DeviceEvent], None]
_handlers: List[EventHandler] = []


def subscribe(handler: EventHandler) -> None:
    _handlers.append(handler)


def publish(event: DeviceEvent) -> None:
    for handler in tuple(_handlers):
        handler(event)


def create_offline_alert(
    repository: DeviceRepository,
    device_id: str,
) -> None:
    alert = AlertResponse(
        device_id=device_id,
        message=f"Device {device_id} went offline.",
        timestamp=datetime.now(timezone.utc),
    )
    repository.save_alert(alert)

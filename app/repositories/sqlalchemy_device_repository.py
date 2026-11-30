from datetime import timezone
from typing import List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import AlertRow, DeviceRow
from app.models import AlertResponse, DeviceResponse, DeviceStatus


class SQLAlchemyDeviceRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    @staticmethod
    def _to_device(row: DeviceRow) -> DeviceResponse:
        return DeviceResponse(
            device_id=row.device_id,
            name=row.name,
            device_type=row.device_type,
            ip_address=row.ip_address,
            status=row.status,
        )

    def add_device(self, device: DeviceResponse) -> None:
        self.session.add(DeviceRow(**device.dict()))

    def list_devices(self) -> List[DeviceResponse]:
        rows = self.session.scalars(select(DeviceRow)).all()
        return [self._to_device(row) for row in rows]

    def get_device(self, device_id: str) -> Optional[DeviceResponse]:
        row = self.session.scalar(
            select(DeviceRow).where(DeviceRow.device_id == device_id)
        )
        return self._to_device(row) if row is not None else None

    def update_status(
        self,
        device_id: str,
        status: DeviceStatus,
    ) -> Optional[DeviceResponse]:
        row = self.session.scalar(
            select(DeviceRow).where(DeviceRow.device_id == device_id)
        )
        if row is None:
            return None
        row.status = status
        return self._to_device(row)

    def save_alert(self, alert: AlertResponse) -> None:
        timestamp = alert.timestamp
        if timestamp.utcoffset() is not None:
            timestamp = timestamp.astimezone(timezone.utc)
        self.session.add(
            AlertRow(
                device_id=alert.device_id,
                message=alert.message,
                timestamp=timestamp,
            )
        )

    def list_alerts(self) -> List[AlertResponse]:
        rows = self.session.scalars(select(AlertRow).order_by(AlertRow.id)).all()
        return [
            AlertResponse(
                device_id=row.device_id,
                message=row.message,
                # SQLite stores datetimes without timezone information.
                timestamp=row.timestamp.replace(tzinfo=timezone.utc),
            )
            for row in rows
        ]

    def delete_device(self, device_id: str) -> None:
        row = self.session.scalar(
            select(DeviceRow).where(DeviceRow.device_id == device_id)
        )
        if row is None:
            raise KeyError(device_id)
        self.session.delete(row)

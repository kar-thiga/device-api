from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.database import Base
from app.models import AlertResponse, DeviceResponse
from app.repositories.sqlalchemy_device_repository import SQLAlchemyDeviceRepository
from app.services.device_service import (
    DeviceAlreadyExistsError,
    DeviceNotFoundError,
    DeviceService,
)


@pytest.fixture
def engine(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'repository.db'}")
    Base.metadata.create_all(bind=engine)
    yield engine
    engine.dispose()


def test_device_repository_methods_and_transaction_rollback(engine):
    device = DeviceResponse(
        device_id="device-1",
        name="Core Router",
        device_type="router",
        ip_address="192.168.1.1",
        status="online",
    )
    with Session(engine) as session:
        repository = SQLAlchemyDeviceRepository(session)
        repository.add_device(device)
        assert repository.get_device(device.device_id) == device
        assert repository.list_devices() == [device]
        assert repository.get_device("missing") is None
        assert repository.update_status("missing", "offline") is None
        assert repository.update_status(device.device_id, "offline").status == "offline"
        session.rollback()

    with Session(engine) as session:
        assert SQLAlchemyDeviceRepository(session).list_devices() == []


def test_device_delete_and_missing_delete(engine):
    with Session(engine) as session:
        repository = SQLAlchemyDeviceRepository(session)
        repository.add_device(
            DeviceResponse(
                device_id="device-1",
                name="Core Router",
                device_type="router",
                ip_address="192.168.1.1",
                status="online",
            )
        )
        repository.delete_device("device-1")
        assert repository.get_device("device-1") is None
        with pytest.raises(KeyError):
            repository.delete_device("device-1")


def test_device_service_and_alerts_persist_across_sessions(engine):
    device = DeviceResponse(
        device_id="device-1",
        name="Core Router",
        device_type="router",
        ip_address="192.168.1.1",
        status="online",
    )
    with Session(engine) as session, session.begin():
        service = DeviceService(SQLAlchemyDeviceRepository(session))
        service.register(device)
        service.update_status(device.device_id, "offline")
        service.update_status(device.device_id, "offline")

    with Session(engine) as session:
        repository = SQLAlchemyDeviceRepository(session)
        assert repository.get_device(device.device_id).status == "offline"
        alerts = repository.list_alerts()
        assert len(alerts) == 1
        assert alerts[0].device_id == device.device_id
        assert alerts[0].message == "Device device-1 went offline."
        assert alerts[0].timestamp.tzinfo == timezone.utc


def test_sqlalchemy_service_raises_domain_errors(engine):
    with Session(engine) as session:
        service = DeviceService(SQLAlchemyDeviceRepository(session))
        device = DeviceResponse(
            device_id="device-1",
            name="Core Router",
            device_type="router",
            ip_address="192.168.1.1",
            status="online",
        )
        service.register(device)

        with pytest.raises(DeviceAlreadyExistsError):
            service.register(device)
        with pytest.raises(DeviceNotFoundError):
            service.get_device("missing")
        with pytest.raises(DeviceNotFoundError):
            service.update_status("missing", "offline")


def test_alert_is_persisted_through_repository(engine):
    alert = AlertResponse(
        device_id="device-1",
        message="Device device-1 went offline.",
        timestamp=datetime(2026, 11, 30, tzinfo=timezone.utc),
    )
    with Session(engine) as session, session.begin():
        SQLAlchemyDeviceRepository(session).save_alert(alert)

    with Session(engine) as session:
        assert SQLAlchemyDeviceRepository(session).list_alerts() == [alert]

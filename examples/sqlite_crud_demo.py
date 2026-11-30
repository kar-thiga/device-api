from pathlib import Path
from tempfile import TemporaryDirectory

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.database import Base
from app.db.models import DeviceRow


def main() -> None:
    with TemporaryDirectory() as directory:
        db_path = Path(directory) / "crud-demo.db"
        engine = create_engine(f"sqlite:///{db_path}")
        try:
            Base.metadata.create_all(bind=engine)
            with Session(engine) as session, session.begin():
                device = DeviceRow(
                    device_id="demo-device",
                    name="Demo Router",
                    device_type="router",
                    ip_address="192.0.2.1",
                    status="online",
                )
                session.add(device)
                session.flush()
                print(f"Create: added {device.device_id} ({device.status})")

                found = session.get(DeviceRow, "demo-device")
                if found is None:
                    raise RuntimeError("Demo device was not created")
                print(f"Read: found {found.device_id} ({found.status})")

                found.status = "offline"
                session.flush()
                print(f"Update: set {found.device_id} to {found.status}")

                session.delete(found)
                session.flush()
                if session.get(DeviceRow, "demo-device") is not None:
                    raise RuntimeError("Demo device was not deleted")
                print("Delete: removed demo-device with session.delete()")
        finally:
            engine.dispose()


if __name__ == "__main__":
    main()

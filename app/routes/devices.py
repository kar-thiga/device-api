from typing import List
from uuid import uuid4

from fastapi import APIRouter, Depends, status

from app.db.dependencies import get_device_service
from app.models import (
    AlertResponse,
    DeviceCreate,
    DeviceResponse,
    DeviceSummary,
    HealthResponse,
    ProbeResponse,
    StatusUpdate,
)
from app.services.device_service import DeviceService
from app.services.probe import simulate_device_probe

router = APIRouter()


@router.post(
    "/devices",
    response_model=DeviceResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["devices"],
    responses={409: {"description": "A device with this ID already exists."}},
)
def create_device(
    device: DeviceCreate,
    device_service: DeviceService = Depends(get_device_service),
) -> DeviceResponse:
    registered_device = DeviceResponse(device_id=str(uuid4()), **device.dict())
    return device_service.register(registered_device)


@router.get("/devices", response_model=List[DeviceResponse], tags=["devices"])
def list_devices(
    device_service: DeviceService = Depends(get_device_service),
) -> List[DeviceResponse]:
    return device_service.list()


@router.get(
    "/devices/summary",
    response_model=DeviceSummary,
    tags=["devices"],
)
def get_device_summary(
    device_service: DeviceService = Depends(get_device_service),
) -> DeviceSummary:
    return device_service.get_device_summary()


@router.get(
    "/devices/{device_id}/probe",
    response_model=ProbeResponse,
    tags=["devices"],
    responses={404: {"description": "Device not found."}},
)
async def probe_device(
    device_id: str,
    device_service: DeviceService = Depends(get_device_service),
) -> ProbeResponse:
    device_service.get_device(device_id)
    result = await simulate_device_probe(device_id)
    return ProbeResponse(**result)


@router.get(
    "/devices/{device_id}",
    response_model=DeviceResponse,
    tags=["devices"],
    responses={404: {"description": "Device not found."}},
)
def get_device(
    device_id: str,
    device_service: DeviceService = Depends(get_device_service),
) -> DeviceResponse:
    return device_service.get(device_id)


@router.patch(
    "/devices/{device_id}/status",
    response_model=DeviceResponse,
    tags=["devices"],
    responses={404: {"description": "Device not found."}},
)
def update_device(
    device_id: str,
    changes: StatusUpdate,
    device_service: DeviceService = Depends(get_device_service),
) -> DeviceResponse:
    return device_service.update_status(device_id, changes.status)


@router.get("/alerts", response_model=List[AlertResponse], tags=["alerts"])
def list_alerts(
    device_service: DeviceService = Depends(get_device_service),
) -> List[AlertResponse]:
    return device_service.repository.list_alerts()


@router.get("/health", response_model=HealthResponse, tags=["health"])
def get_health() -> HealthResponse:
    return HealthResponse(status="ok")

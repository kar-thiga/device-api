from typing import List
from uuid import uuid4

from fastapi import APIRouter, HTTPException, status

from app.models import (
    AlertResponse,
    DeviceCreate,
    DeviceResponse,
    HealthResponse,
    StatusUpdate,
)
from app.services.device_service import (
    DeviceAlreadyExistsError,
    DeviceNotFoundError,
    DeviceService,
)

router = APIRouter()
device_service = DeviceService()


@router.post(
    "/devices",
    response_model=DeviceResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["devices"],
    responses={409: {"description": "A device with this ID already exists."}},
)
def create_device(device: DeviceCreate) -> DeviceResponse:
    registered_device = DeviceResponse(device_id=str(uuid4()), **device.dict())
    try:
        return device_service.register(registered_device)
    except DeviceAlreadyExistsError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error))


@router.get("/devices", response_model=List[DeviceResponse], tags=["devices"])
def list_devices() -> List[DeviceResponse]:
    return device_service.list()


@router.get(
    "/devices/{device_id}",
    response_model=DeviceResponse,
    tags=["devices"],
    responses={404: {"description": "Device not found."}},
)
def get_device(device_id: str) -> DeviceResponse:
    try:
        return device_service.get(device_id)
    except DeviceNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error))


@router.patch(
    "/devices/{device_id}/status",
    response_model=DeviceResponse,
    tags=["devices"],
    responses={404: {"description": "Device not found."}},
)
def update_device(device_id: str, changes: StatusUpdate) -> DeviceResponse:
    try:
        return device_service.update_status(device_id, changes.status)
    except DeviceNotFoundError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error))


@router.get("/alerts", response_model=List[AlertResponse], tags=["alerts"])
def list_alerts() -> List[AlertResponse]:
    return device_service.repository.list_alerts()


@router.get("/health", response_model=HealthResponse, tags=["health"])
def get_health() -> HealthResponse:
    return HealthResponse(status="ok")

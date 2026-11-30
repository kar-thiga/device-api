import ipaddress
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, validator


DeviceStatus = Literal["online", "offline"]
DeviceType = Literal["router", "switch", "server"]


class DeviceCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    device_type: DeviceType
    ip_address: str
    status: DeviceStatus = "online"

    class Config:
        schema_extra = {
            "example": {
                "name": "Core Router",
                "device_type": "router",
                "ip_address": "192.168.1.1",
                "status": "online",
            }
        }

    @validator("ip_address")
    def validate_ipv4(cls, value: str) -> str:
        try:
            return str(ipaddress.IPv4Address(value))
        except ipaddress.AddressValueError as error:
            raise ValueError("ip_address must be a valid IPv4 address") from error


class DeviceResponse(BaseModel):
    device_id: str
    name: str
    device_type: DeviceType
    ip_address: str
    status: DeviceStatus


class StatusUpdate(BaseModel):
    status: DeviceStatus

    class Config:
        schema_extra = {"example": {"status": "offline"}}


class AlertResponse(BaseModel):
    device_id: str
    message: str
    timestamp: datetime


class HealthResponse(BaseModel):
    status: Literal["ok"]


class DeviceSummary(BaseModel):
    total_devices: int
    online_count: int
    offline_count: int
    device_types: list[DeviceType]


class ProbeResponse(BaseModel):
    device_id: str
    reachable: bool
    simulated: bool

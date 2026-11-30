from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import Depends, FastAPI, Request, status
from fastapi.responses import JSONResponse

from app.db.database import engine, get_session
from app.db.models import Base
from app.routes.devices import router as devices_router
from app.services.device_service import DeviceAlreadyExistsError, DeviceNotFoundError


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(
    title="Device API",
    lifespan=lifespan,
    dependencies=[Depends(get_session, scope="function")],
)
app.include_router(devices_router)


@app.exception_handler(DeviceAlreadyExistsError)
async def handle_device_already_exists(
    request: Request,
    error: DeviceAlreadyExistsError,
) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content={"detail": str(error)},
    )


@app.exception_handler(DeviceNotFoundError)
async def handle_device_not_found(
    request: Request,
    error: DeviceNotFoundError,
) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_404_NOT_FOUND,
        content={"detail": str(error)},
    )

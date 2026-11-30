from contextlib import asynccontextmanager
import time
from typing import AsyncIterator, Awaitable, Callable
from uuid import uuid4

import structlog
from fastapi import Depends, FastAPI, Request, status
from fastapi.responses import JSONResponse, PlainTextResponse, Response

from app.db.database import engine, get_session
from app.db.models import Base
from app.logging_config import configure_logging, is_safe_request_id
from app.routes.devices import router as devices_router
from app.services.device_service import DeviceAlreadyExistsError, DeviceNotFoundError


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    configure_logging()
    Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(
    title="Device API",
    lifespan=lifespan,
    dependencies=[Depends(get_session, scope="function")],
)
app.include_router(devices_router)
request_logger = structlog.get_logger("netpulse.requests")
device_logger = structlog.get_logger("netpulse.devices")


@app.middleware("http")
async def request_id_middleware(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    structlog.contextvars.clear_contextvars()
    started = time.perf_counter()
    request_id = request.headers.get("X-Request-ID")
    if not is_safe_request_id(request_id):
        request_id = uuid4().hex
    request.state.request_id = request_id
    structlog.contextvars.bind_contextvars(request_id=request_id)
    status_code = status.HTTP_500_INTERNAL_SERVER_ERROR
    try:
        response = await call_next(request)
        status_code = response.status_code
        response.headers["X-Request-ID"] = request_id
        return response
    except Exception as error:
        request_logger.exception("request_failed", error_type=type(error).__name__)
        raise
    finally:
        try:
            route = request.scope.get("route")
            path = getattr(route, "path", None) or "/[redacted]"
            request_logger.info(
                "request_completed",
                method=request.method,
                path=path,
                status_code=status_code,
                duration_ms=round((time.perf_counter() - started) * 1000, 3),
            )
        finally:
            structlog.contextvars.clear_contextvars()


@app.exception_handler(Exception)
async def handle_server_error(request: Request, error: Exception) -> PlainTextResponse:
    # ServerErrorMiddleware sends this response after request middleware has exited.
    request_id = getattr(request.state, "request_id", None) or uuid4().hex
    return PlainTextResponse(
        "Internal Server Error",
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        headers={"X-Request-ID": request_id},
    )


@app.exception_handler(DeviceAlreadyExistsError)
async def handle_device_already_exists(
    request: Request,
    error: DeviceAlreadyExistsError,
) -> JSONResponse:
    device_logger.warning(
        "device_domain_error",
        error_type=type(error).__name__,
        device_id=getattr(request.state, "device_id", None),
    )
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content={"detail": str(error)},
    )


@app.exception_handler(DeviceNotFoundError)
async def handle_device_not_found(
    request: Request,
    error: DeviceNotFoundError,
) -> JSONResponse:
    device_logger.warning(
        "device_domain_error",
        error_type=type(error).__name__,
        device_id=request.path_params.get("device_id"),
    )
    return JSONResponse(
        status_code=status.HTTP_404_NOT_FOUND,
        content={"detail": str(error)},
    )

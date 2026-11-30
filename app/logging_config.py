import logging
import re
import sys
from typing import Optional
from uuid import UUID

import structlog


_SENSITIVE_FIELDS = frozenset({"password", "token", "api_key", "authorization", "secret"})


def is_safe_request_id(request_id: Optional[str]) -> bool:
    return (
        isinstance(request_id, str)
        and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", request_id) is not None
    )


def _safe_device_id(device_id: Optional[str]) -> Optional[str]:
    if not isinstance(device_id, str):
        return None
    try:
        parsed_id = UUID(device_id)
    except ValueError:
        return None
    return device_id if parsed_id.version == 4 and str(parsed_id) == device_id else None


def _safe_fields(_, __, event_dict):
    request_id = event_dict.get("request_id")
    result = {
        "event": event_dict["event"],
        "level": event_dict["level"],
        "timestamp": event_dict["timestamp"],
        "device_id": _safe_device_id(event_dict.get("device_id")),
        "request_id": request_id if is_safe_request_id(request_id) else None,
    }
    if event_dict["event"] == "request_completed":
        for key in ("method", "path", "status_code", "duration_ms"):
            result[key] = event_dict[key]
    elif event_dict["event"] == "device_domain_error":
        result["error_type"] = event_dict["error_type"]
    elif event_dict["event"] == "request_failed":
        result["error_type"] = event_dict["error_type"]
        traceback = sys.exc_info()[2]
        frames = []
        while traceback is not None:
            frames.append({
                "function": traceback.tb_frame.f_code.co_name,
                "line": traceback.tb_lineno,
            })
            traceback = traceback.tb_next
        result["stack_trace"] = frames
    return result


def redact_sensitive_fields(_, __, event_dict):
    return {
        key: "***" if isinstance(key, str) and key.casefold() in _SENSITIVE_FIELDS else value
        for key, value in event_dict.items()
    }


def _disable_native_traceback(_, method_name, rendered):
    if method_name == "exception":
        # Logger.exception otherwise appends the original, unsanitized traceback.
        return (rendered,), {"exc_info": None}
    return rendered


def configure_logging() -> None:
    logger = logging.getLogger("netpulse")
    logger.setLevel(logging.INFO)
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)
    logger.propagate = False

    structlog.configure(
        processors=[
            structlog.stdlib.filter_by_level,
            structlog.contextvars.merge_contextvars,
            structlog.stdlib.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            _safe_fields,
            redact_sensitive_fields,
            structlog.processors.JSONRenderer(),
            _disable_native_traceback,
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=False,
    )

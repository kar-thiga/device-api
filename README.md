# Device API

A small FastAPI modular monolith with SQLite-backed device and alert storage.

Install dependencies and start the development server:

```bash
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --reload
```

The API is available at `http://127.0.0.1:8000`; interactive documentation is at `/docs`.

On startup, the app creates `netpulse.db` and its tables if needed. Device and alert data persist across restarts.

Run `python -m pytest` to test against temporary SQLite databases, without using `netpulse.db`.

Run `python -m examples.sqlite_crud_demo` to see CRUD operations, including deletion, in a temporary database.

## Logging

Application logs are JSON, for example:

```json
{"event":"device_status_changed","level":"info","timestamp":"2026-01-01T12:00:00Z","request_id":"lab-trace-401","device_id":"00000000-0000-4000-8000-000000000001"}
{"event":"request_completed","level":"info","timestamp":"2026-01-01T12:00:00Z","request_id":"lab-trace-401","device_id":null,"method":"PATCH","path":"/devices/{device_id}/status","status_code":200,"duration_ms":4.9}
```

`request_id` correlates events from one request; it can be supplied by a client and is not guaranteed to be unique. `device_id` identifies a device across requests. Only canonical UUIDv4 device IDs are included; other IDs are logged as `null`. Completion events may have a null device ID and can precede post-commit workflow events.

INFO covers successful workflows and request completion, WARNING covers handled device domain errors, and ERROR covers unexpected exceptions. Application error events include sanitized stack frames, not exception messages.

Requests accept an `X-Request-ID` of 1-64 ASCII letters, digits, underscores, or hyphens; invalid or missing IDs are replaced with a generated ID and returned in the response header.

Request-completion events include route templates and elapsed time. Unmatched paths are redacted; query strings and request bodies are not logged.

Top-level sensitive field names are redacted as a last-resort safety net. The application also filters events to an allowlist, so fields such as `token` are omitted. Developers must still avoid logging whole bodies, personal data, and nested sensitive structures; the redactor does not inspect nested values. Do not put secrets in URLs: Uvicorn's separate access logs can include raw paths and query strings, and server exception logs may include exception details.

## Database and concurrency

SQLAlchemy and SQLite access are synchronous. FastAPI runs synchronous routes in a worker thread, but synchronous database calls made inside an async route, such as the probe, can block the ASGI event loop. This is simple for a lab; slow database operations or high concurrency may require an async database layer or explicit thread offloading.

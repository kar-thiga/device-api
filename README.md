# Device API

A small FastAPI modular monolith with SQLite-backed device and alert storage.

Install dependencies and start the development server:

```bash
python -m pip install -r requirements.txt
uvicorn app.main:app --reload
```

The API is available at `http://127.0.0.1:8000`; interactive documentation is at `/docs`.

On startup, the app creates `netpulse.db` and its tables if needed. Device and alert data persist across restarts.

Run `python -m examples.sqlite_crud_demo` to see CRUD operations, including deletion, in a temporary database.

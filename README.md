# Device API

A small FastAPI modular monolith with in-memory device storage.

Install dependencies and start the development server:

```bash
python -m pip install -r requirements.txt
uvicorn app.main:app --reload
```

The API is available at `http://127.0.0.1:8000`; interactive documentation is at `/docs`.

Device and alert data are kept in memory, so they persist across requests but reset when the app process restarts.

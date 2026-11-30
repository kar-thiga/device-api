from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect

from app.db import database
from app.main import app


def test_session_commits_and_closes(monkeypatch):
    session = Mock()
    monkeypatch.setattr(database, "SessionLocal", lambda: session)
    dependency = database.get_session()

    assert next(dependency) is session
    with pytest.raises(StopIteration):
        next(dependency)

    session.commit.assert_called_once_with()
    session.rollback.assert_not_called()
    session.close.assert_called_once_with()


@pytest.mark.parametrize("failure_at_commit", [False, True])
def test_session_rolls_back_and_closes_on_exception(monkeypatch, failure_at_commit):
    session = Mock()
    monkeypatch.setattr(database, "SessionLocal", lambda: session)
    dependency = database.get_session()
    next(dependency)
    error = RuntimeError("transaction failed")

    with pytest.raises(RuntimeError, match="transaction failed"):
        if failure_at_commit:
            session.commit.side_effect = error
            next(dependency)
        else:
            dependency.throw(error)

    session.rollback.assert_called_once_with()
    session.close.assert_called_once_with()


def test_commit_failure_is_returned_before_response(monkeypatch):
    session = Mock()
    session.commit.side_effect = RuntimeError("commit failed")
    monkeypatch.setattr(database, "SessionLocal", lambda: session)

    response = TestClient(app, raise_server_exceptions=False).get("/health")

    assert response.status_code == 500
    session.rollback.assert_called_once_with()
    session.close.assert_called_once_with()


def test_startup_creates_tables(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    monkeypatch.setattr("app.main.engine", engine)

    try:
        with TestClient(app):
            inspector = inspect(engine)
            assert set(inspector.get_table_names()) == {"devices", "alerts"}
            assert {column["name"] for column in inspector.get_columns("devices")} == {
                "device_id", "name", "device_type", "ip_address", "status"
            }
            assert {column["name"] for column in inspector.get_columns("alerts")} == {
                "id", "device_id", "message", "timestamp"
            }
    finally:
        engine.dispose()

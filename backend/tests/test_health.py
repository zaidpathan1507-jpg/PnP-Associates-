from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)


def test_liveness_does_not_need_database():
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_readiness_returns_503_when_database_is_unavailable(monkeypatch):
    from app.api.v1.routes import health

    def unavailable():
        raise ConnectionError("Database unavailable")

    monkeypatch.setattr(health, "get_engine", unavailable)
    response = client.get("/api/v1/health/ready")
    assert response.status_code == 503
    assert response.json()["database"] == "disconnected"


def test_readiness_checks_database(monkeypatch):
    from contextlib import contextmanager
    from app.api.v1.routes import health

    class Engine:
        @contextmanager
        def connect(self):
            yield self

        def execute(self, statement):
            assert str(statement) == "SELECT 1"

    monkeypatch.setattr(health, "get_engine", Engine)
    assert client.get("/api/v1/health/ready").json()["database"] == "connected"

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import text
from app.db.session import get_engine

router = APIRouter(tags=["System"])


@router.get("/health")
def health() -> dict[str, str]:
    """Liveness probe; works without a running database."""
    return {"status": "ok", "service": "pp-associates-api", "version": "0.1.0"}


@router.get("/health/ready", response_model=None)
def readiness():
    """Readiness probe verifies PostgreSQL connectivity without changing data."""
    try:
        with get_engine().connect() as connection:
            connection.execute(text("SELECT 1"))
    except Exception:
        return JSONResponse(status_code=503, content={"status": "unavailable", "database": "disconnected"})
    return {"status": "ready", "database": "connected"}

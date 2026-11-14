from fastapi import APIRouter, Response, status

from app.core.database import database_is_available

router = APIRouter()


@router.get("/healthz")
def healthz() -> dict[str, str]:
    """Liveness probe: the API process can accept HTTP requests."""
    return {"status": "ok"}


@router.get("/readyz")
def readyz(response: Response) -> dict[str, str]:
    """Readiness probe: PostgreSQL is accepting a minimal query."""
    if database_is_available():
        return {"status": "ready"}
    response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {"status": "not_ready"}

from fastapi import FastAPI

from app.api.routes.characters import router as characters_router
from app.api.routes.corporations import router as corporations_router
from app.api.routes.favorites import router as favorites_router
from app.api.routes.health import router as health_router
from app.api.routes.live_activity import router as live_activity_router
from app.api.routes.residency_history import router as residency_history_router
from app.api.routes.search import router as search_router
from app.api.routes.setup import router as setup_router
from app.api.routes.systems import router as systems_router
from app.api.routes.updates import router as updates_router
from app.core.config import settings

app = FastAPI(
    title="Liminal API",
    version="0.1.0",
    docs_url="/docs" if settings.debug else None,
    redoc_url=None,
)
app.include_router(favorites_router, prefix="/api/v1", tags=["favorites"])
app.include_router(health_router, prefix="/api/v1", tags=["health"])
app.include_router(live_activity_router, prefix="/api/v1", tags=["live-activity"])
app.include_router(systems_router, prefix="/api/v1", tags=["systems"])
app.include_router(corporations_router, prefix="/api/v1", tags=["corporations"])
app.include_router(characters_router, prefix="/api/v1", tags=["characters"])
app.include_router(search_router, prefix="/api/v1", tags=["search"])
app.include_router(residency_history_router, prefix="/api/v1", tags=["residency-history"])
app.include_router(setup_router, prefix="/api/v1", tags=["setup"])
app.include_router(updates_router, prefix="/api/v1", tags=["updates"])


@app.get("/health", include_in_schema=False)
def legacy_health() -> dict[str, str]:
    """Temporary compatibility endpoint for the first local scaffold."""
    return {"status": "ok"}

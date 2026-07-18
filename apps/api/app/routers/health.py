from app.config import settings
from app.schemas.health import HealthResponse
from fastapi import APIRouter

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(ok=True, service="bike-art-api")


@router.get("/health/routing")
def routing_health() -> dict:
    return {
        "routingProvider": settings.routing_provider,
        "valhallaUrl": settings.valhalla_url,
        "valhallaTimeoutSeconds": settings.valhalla_timeout_seconds,
        "corsOrigins": settings.cors_origins,
    }

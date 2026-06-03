from fastapi import APIRouter, status
from fastapi.responses import JSONResponse


def create_health_router(app_state_ref) -> APIRouter:
    """Returns router with liveness and readiness checks."""
    router = APIRouter()

    @router.get("/healthz", include_in_schema=False)
    async def healthz():
        return {"status": "ok"}

    @router.get("/readyz", include_in_schema=False)
    async def readyz():
        if not hasattr(app_state_ref, "config_data"):
            return JSONResponse(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                content={"status": "not_ready"},
            )

        for flag_name in (
            "health_check_passed",
            "health_check",
            "ready",
            "is_ready",
            "healthy",
        ):
            if getattr(app_state_ref, flag_name, None) is False:
                return JSONResponse(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    content={"status": "not_ready"},
                )

        return {"status": "ready"}

    return router

import os

from fastapi import APIRouter

router = APIRouter(tags=["Health"])


def get_deployed_commit() -> str:
    """Return the deployed Git commit SHA without exposing other environment data."""
    for variable in ("RENDER_GIT_COMMIT", "GITHUB_SHA"):
        value = os.environ.get(variable, "").strip()
        if value:
            return value
    return "unknown"


@router.get("/health")
async def health_check():
    return {"status": "ok", "version": "1.0.0"}


@router.get("/version")
async def version():
    return {"commit": get_deployed_commit()}

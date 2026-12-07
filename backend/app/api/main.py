"""API v1 router assembly."""

from fastapi import APIRouter

from app.api.routes import (
    analyses,
    elements,
    findings,
    mappings,
    projects,
    units,
    utils,
)

api_router = APIRouter()
api_router.include_router(analyses.router)
api_router.include_router(projects.router)
api_router.include_router(units.router)
api_router.include_router(elements.router)
api_router.include_router(findings.router)
api_router.include_router(mappings.router)
api_router.include_router(utils.router)

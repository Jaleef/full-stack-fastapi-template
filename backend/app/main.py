"""FastAPI application entry point."""

from pathlib import Path

import sentry_sdk
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.routing import APIRoute
from starlette.middleware.cors import CORSMiddleware

from app.api.main import api_router
from app.core.config import settings

FRONTEND_DIR = Path(__file__).parent / "frontend"


def custom_generate_unique_id(route: APIRoute) -> str:
    """为路由生成稳定的 OpenAPI operation id。"""
    tag = route.tags[0] if route.tags else "frontend"
    return f"{tag}-{route.name}"


if settings.SENTRY_DSN:
    sentry_sdk.init(dsn=settings.SENTRY_DSN, enable_tracing=True)

app = FastAPI(
    title=settings.PROJECT_NAME,
    openapi_url=f"{settings.API_V1_STR}/openapi.json",
    generate_unique_id_function=custom_generate_unique_id,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.FRONTEND_HOST],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router, prefix=settings.API_V1_STR)

if FRONTEND_DIR.exists():
    app.frontend("/", directory=FRONTEND_DIR)

    @app.get("/{full_path:path}", include_in_schema=False)
    def frontend_fallback(full_path: str) -> FileResponse:
        """把前端路由刷新回退到 index.html。"""
        api_prefix = settings.API_V1_STR.lstrip("/")
        if full_path == "api" or full_path.startswith(f"{api_prefix}/"):
            raise HTTPException(status_code=404, detail="Not Found")

        root = FRONTEND_DIR.resolve()
        candidate = (root / full_path).resolve()
        if candidate.is_relative_to(root) and candidate.is_file():
            return FileResponse(candidate)

        index = root / "index.html"
        if not index.exists():
            raise HTTPException(status_code=404, detail="前端未构建")
        return FileResponse(index)

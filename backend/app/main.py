"""Application factory. Run with: uvicorn app.main:app

Spring analogue: create_app() plays the role of the @SpringBootApplication context setup;
routers are like @RestController classes registered with the app.
"""

import logging
import time
import uuid
from collections.abc import Awaitable, Callable

from fastapi import Depends, FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api import agent, auth, callbacks, calls, clinic, health, integrations, overview, users
from app.api.deps import csrf_guard
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.vapi import webhook

log = logging.getLogger("app.request")


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)

    app = FastAPI(
        title="DentaVoice API",
        version="0.1.0",
        docs_url="/docs" if settings.is_dev_like else None,
        openapi_url="/openapi.json" if settings.is_dev_like else None,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["content-type", "x-requested-with"],
    )

    @app.middleware("http")
    async def request_log(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        # Logs method, route template, status and timing only: no query strings, bodies or headers.
        started = time.perf_counter()
        request_id = uuid.uuid4().hex[:12]
        response = await call_next(request)
        route = request.scope.get("route")
        log.info(
            "request",
            extra={
                "request_id": request_id,
                "method": request.method,
                "route": getattr(route, "path", "unmatched"),
                "status": response.status_code,
                "ms": round((time.perf_counter() - started) * 1000, 1),
            },
        )
        response.headers["x-request-id"] = request_id
        return response

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        # FastAPI's default echoes the rejected input back; inputs can be PHI, so send locations only.
        errors = [
            {"loc": list(e.get("loc", [])), "msg": e.get("msg", "invalid"), "type": e.get("type")}
            for e in exc.errors()
        ]
        return JSONResponse({"detail": errors}, status_code=422)

    app.include_router(health.router)
    app.include_router(webhook.router)  # authenticated by the Vapi credential, not cookies
    protected = [Depends(csrf_guard)]
    for module in (auth, calls, overview, callbacks, clinic, users, agent, integrations):
        app.include_router(module.router, dependencies=protected)
    return app


app = create_app()

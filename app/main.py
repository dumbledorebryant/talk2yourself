from contextlib import asynccontextmanager

import sentry_sdk
import structlog
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import settings
from app.core.database import engine
from app.core.exceptions import AppException

logger = structlog.get_logger()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Application startup / shutdown lifecycle.
    Use this hook to validate external connections (DB, Redis) before
    the server starts accepting traffic.
    """
    logger.info("starting_up", app=settings.APP_NAME, version=settings.APP_VERSION)
    yield
    logger.info("shutting_down")
    await engine.dispose()


# ── Sentry: initialize before app creation so it captures startup errors ──────
if settings.SENTRY_DSN:
    sentry_sdk.init(
        dsn=settings.SENTRY_DSN,
        traces_sample_rate=0.1,  # 10% of transactions traced in prod
        environment="development" if settings.DEBUG else "production",
    )

app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    # Disable interactive docs in production to reduce attack surface
    docs_url="/docs" if settings.DEBUG else None,
    redoc_url="/redoc" if settings.DEBUG else None,
    lifespan=lifespan,
)

# ── CORS ──────────────────────────────────────────────────────────────────────
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"] if settings.DEBUG else ["https://yourdomain.com"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ── Exception handlers ────────────────────────────────────────────────────────
@app.exception_handler(AppException)
async def app_exception_handler(request: Request, exc: AppException) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.message},
    )


# ── Health check ──────────────────────────────────────────────────────────────
@app.get("/health", tags=["infra"])
async def health_check():
    return {"status": "healthy", "version": settings.APP_VERSION}


# ── Routers ───────────────────────────────────────────────────────────────────
from app.api.v1.router import router  # noqa: E402 — import after app creation

app.include_router(router)

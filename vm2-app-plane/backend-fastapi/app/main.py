from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import settings
from app.core.database import AsyncSessionLocal, engine
from app.routers import (
    analytics,
    approval,
    auth,
    dashboard,
    health,
    ingest,
    logistics,
    notifications,
    shop,
    store,
    users,
)
from app.services.auth_service import bootstrap_executive_users
from app.services.kopibara_seed import seed_kopibara_if_empty
from app.services.shop_service import cleanup_expired_shop_events

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize Kopibara PostgreSQL seed, expire old shop events, and seed bootstrap executives."""
    try:
        async with AsyncSessionLocal() as pg_db:
            await seed_kopibara_if_empty(pg_db)
            await cleanup_expired_shop_events(pg_db, commit=True)
            await bootstrap_executive_users(pg_db)
    except Exception as exc:
        logger.warning("Kopibara PostgreSQL startup init skipped/deferred: %s", exc)
    yield
    await engine.dispose()


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    docs_url="/docs" if settings.ENABLE_DOCS else None,
    redoc_url="/redoc" if settings.ENABLE_DOCS else None,
    openapi_url="/openapi.json" if settings.ENABLE_DOCS else None,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(users.router)
app.include_router(ingest.router)
app.include_router(approval.router)
app.include_router(dashboard.router)
app.include_router(health.router)
app.include_router(shop.router)
app.include_router(store.router)
app.include_router(logistics.router)
app.include_router(analytics.router)
app.include_router(notifications.router)


@app.get("/", tags=["Root"])
async def root() -> dict[str, str]:
    """Basic API liveness endpoint."""
    return {
        "service": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "status": "ok",
    }

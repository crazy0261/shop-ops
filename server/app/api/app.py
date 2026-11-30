"""FastAPI 应用工厂：中间件、错误处理器与后续域路由都从这里挂载。"""

from __future__ import annotations

from fastapi import FastAPI

from app.api.errors import register_exception_handlers
from app.api.session_routes import router as session_router
from app.api.trace import trace_middleware
from app.domains.listing.api import router as listing_router
from app.domains.pricing.api import router as pricing_router
from app.domains.sourcing.api import router as sourcing_router


def create_app() -> FastAPI:
    app = FastAPI(title="shop-ops", version="0.0.0")
    app.middleware("http")(trace_middleware)
    register_exception_handlers(app)
    app.include_router(session_router)
    app.include_router(sourcing_router)
    app.include_router(pricing_router)
    app.include_router(listing_router)
    return app

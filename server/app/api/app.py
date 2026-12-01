"""FastAPI 应用工厂：中间件、错误处理器与后续域路由都从这里挂载。"""

from __future__ import annotations

from fastapi import FastAPI

from app.api.errors import register_exception_handlers
from app.api.core_routes import router as core_router
from app.api.session_routes import router as session_router
from app.api.trace import trace_middleware
from app.domains.content.api import router as content_router
from app.domains.finance.api import router as finance_router
from app.domains.insight.api import router as insight_router
from app.domains.listing.api import router as listing_router
from app.domains.pricing.api import router as pricing_router
from app.domains.platform.api import router as platform_router
from app.domains.publish.api import router as publish_router
from app.domains.settings.api import router as settings_router
from app.domains.sourcing.api import router as sourcing_router


def create_app() -> FastAPI:
    app = FastAPI(title="shop-ops", version="0.0.0")
    app.middleware("http")(trace_middleware)
    register_exception_handlers(app)
    app.include_router(session_router)
    app.include_router(core_router)
    app.include_router(sourcing_router)
    app.include_router(pricing_router)
    app.include_router(listing_router)
    app.include_router(content_router)
    app.include_router(publish_router)
    app.include_router(finance_router)
    app.include_router(insight_router)
    app.include_router(settings_router)
    app.include_router(platform_router)
    return app

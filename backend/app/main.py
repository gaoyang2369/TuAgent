from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.api.v1.router import router
from app.core.config import Settings
from app.core.database import business_engine
from app.core.errors import install_error_handlers
from app.services.agent_factory import AgentFactory
from app.services.runtime_service import ActiveRunRegistry


def create_app(settings: Settings | None = None) -> FastAPI:
    """Start with uvicorn app.main:create_app --factory from backend/."""
    settings = settings or Settings()
    factory = AgentFactory(settings)

    @asynccontextmanager
    async def lifespan(app):
        engine = business_engine(settings.business_url)
        app.state.sessions = async_sessionmaker(engine, expire_on_commit=False)
        try:
            yield
        finally:
            await app.state.runs.shutdown()
            await factory.close()
            await engine.dispose()

    app = FastAPI(title="TuAgent", lifespan=lifespan)
    app.state.settings = settings
    app.state.runs = ActiveRunRegistry()
    app.state.agent_factory = factory
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
        expose_headers=["X-Request-Id"],
    )
    install_error_handlers(app)
    app.include_router(router)
    return app

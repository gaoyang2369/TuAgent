import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.api.v1.router import router
from app.core.config import Settings
from app.core.database import business_engine
from app.core.errors import install_error_handlers
from app.core.logging import RequestContextMiddleware, structured_logging
from app.services.agent_factory import AgentFactory
from app.services.flight_recorder import FlightRecorder
from app.services.manual_jobs import ManualJobRunner
from app.services.metrics import Metrics, TimedTelemetrySource
from app.services.rate_limit import MemoryRateLimiter, RequestWindow
from app.services.runtime_service import ActiveRunRegistry
from app.services.voice_service import VoiceService
from app.services.wake_registry import WakeRegistry


def create_app(settings: Settings | None = None) -> FastAPI:
    """Start with uvicorn app.main:create_app --factory from backend/."""
    settings = settings or Settings()
    factory = AgentFactory(settings)

    @asynccontextmanager
    async def lifespan(app):
        with structured_logging():
            engine = business_engine(settings.business_url)
            app.state.sessions = async_sessionmaker(engine, expire_on_commit=False)
            app.state.manual_jobs = ManualJobRunner(settings, app.state.sessions)
            try:
                app.state.runs.reconciled = False
                try:
                    await app.state.runs.recover(app.state.sessions)
                except OperationalError:
                    # Keep /health available. The first run must finish recovery first.
                    logging.getLogger(__name__).warning(
                        "Startup trace reconciliation pending"
                    )
                sweep = (
                    asyncio.create_task(app.state.flight_recorder.maintain())
                    if settings.enable_run_flight_recorder
                    else None
                )
                preload = asyncio.create_task(app.state.voice.preload())
                try:
                    yield
                finally:
                    await preload
                    if sweep is not None:
                        sweep.cancel()
                        await asyncio.gather(sweep, return_exceptions=True)
            finally:
                await app.state.runs.shutdown()
                await app.state.manual_jobs.shutdown()
                await app.state.voice.aclose()
                await factory.close()
                await engine.dispose()

    app = FastAPI(title="TuAgent", lifespan=lifespan)
    app.state.settings = settings
    app.state.voice = VoiceService(settings)
    app.state.wake = WakeRegistry()
    app.state.wake_limit = RequestWindow(settings.voice_requests_per_minute_per_user)
    app.state.voice_limit = RequestWindow(settings.voice_requests_per_minute_per_user)
    app.state.rate_limiter = MemoryRateLimiter(
        settings.max_concurrent_runs, settings.runs_per_minute_per_user
    )
    app.state.runs = ActiveRunRegistry()
    app.state.metrics = Metrics(app.state.runs)
    app.state.flight_recorder = FlightRecorder(settings)
    factory.source = TimedTelemetrySource(factory.source, app.state.metrics)
    app.state.agent_factory = factory
    app.state.telemetry_source = factory.source
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "Range",
            "If-Range",
            "Idempotency-Key",
            "X-Request-Id",
            "traceparent",
        ],
        expose_headers=[
            "X-Request-Id",
            "Retry-After",
            "Accept-Ranges",
            "Content-Range",
            "Content-Length",
            "Content-Disposition",
        ],
    )
    install_error_handlers(app)
    app.add_middleware(RequestContextMiddleware, settings=settings)
    app.include_router(router)
    return app

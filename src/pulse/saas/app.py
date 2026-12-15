from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from pulse.saas.config import get_settings
from pulse.saas.database.session import (
    check_database_connection,
    get_engine,
    get_session_factory,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    get_settings()

    try:
        yield
    finally:
        if get_engine.cache_info().currsize:
            get_engine().dispose()

        get_session_factory.cache_clear()
        get_engine.cache_clear()


def create_app() -> FastAPI:
    app = FastAPI(
        title="Pulse SaaS",
        version="1.5.0-dev",
        lifespan=lifespan,
    )

    @app.get("/health")
    def health():
        return {
            "status": "healthy",
            "service": "pulse-saas",
        }

    @app.get("/ready")
    def readiness():
        try:
            if check_database_connection():
                return {
                    "status": "ready",
                    "database": "available",
                }
        except SQLAlchemyError:
            pass

        return JSONResponse(
            status_code=503,
            content={
                "status": "not_ready",
                "database": "unavailable",
            },
        )

    return app


app = create_app()

from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI

from .database import ServiceDatabase, get_session


def create_service_app(
    title: str,
    routers: Sequence[APIRouter],
    database: ServiceDatabase | None = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        if database is not None:
            database.init_database()
        yield
        if database is not None:
            database.dispose()

    app = FastAPI(title=title, lifespan=lifespan)
    if database is not None:
        app.dependency_overrides[get_session] = database.get_session
    for router in routers:
        app.include_router(router)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app

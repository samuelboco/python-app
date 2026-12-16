from collections.abc import AsyncGenerator, Callable, Generator, Sequence
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI
from sqlmodel import Session

from .database import ServiceDatabase, get_session


SessionDependency = Callable[[], Generator[Session, None, None]]
DatabaseInitializer = Callable[[], None]


def create_service_app(
    title: str,
    routers: Sequence[APIRouter],
    database: ServiceDatabase | None = None,
    session_dependency: SessionDependency = get_session,
    database_initializer: DatabaseInitializer | None = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncGenerator[None, None]:
        if database is not None:
            database.init_database()
            if database_initializer is not None:
                database_initializer()
        yield
        if database is not None:
            database.dispose()

    app = FastAPI(title=title, lifespan=lifespan)
    if database is not None:
        app.dependency_overrides[session_dependency] = database.get_session
    for router in routers:
        app.include_router(router)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app

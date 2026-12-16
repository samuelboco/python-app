import os
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlmodel import SQLModel

from .data_science import router as pandas_router
from .database import ServiceDatabase, get_auth_session, get_items_session
from .items import router as items_router
from .machine_learning_api import router as machine_learning_router
from .users import router as auth_router
from .web_scraping_api import router as web_scraping_router


def _required_database_url(name: str) -> str:
    value = os.getenv(name) or os.getenv("DATABASE_URL")
    if not value:
        raise RuntimeError(
            f"{name} or DATABASE_URL must be configured for the Cloud deployment."
        )
    return value


auth_database = ServiceDatabase(
    _required_database_url("AUTH_DATABASE_URL"),
    tables=[SQLModel.metadata.tables["users"]],
)
items_database = ServiceDatabase(
    _required_database_url("ITEMS_DATABASE_URL"),
    tables=[SQLModel.metadata.tables["items"]],
)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncGenerator[None, None]:
    try:
        auth_database.init_database()
        items_database.init_database()
        yield
    finally:
        auth_database.dispose()
        items_database.dispose()


app = FastAPI(title="Python App", lifespan=lifespan)
app.dependency_overrides[get_auth_session] = auth_database.get_session
app.dependency_overrides[get_items_session] = items_database.get_session
app.include_router(auth_router)
app.include_router(items_router)
app.include_router(pandas_router)
app.include_router(machine_learning_router)
app.include_router(web_scraping_router)


@app.get("/")
def root() -> dict[str, str]:
    return {"message": "Hello World"}


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}

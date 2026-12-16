import os
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlmodel import SQLModel

from .data_science import router as pandas_router
from .database import ServiceDatabase, get_items_session
from .items import migrate_legacy_item_owner, router as items_router
from .machine_learning_api import router as machine_learning_router
from .rate_limit import RateLimitMiddleware
from .web_scraping_api import router as web_scraping_router


def _required_database_url() -> str:
    value = os.getenv("ITEMS_DATABASE_URL") or os.getenv("DATABASE_URL")
    if not value:
        raise RuntimeError(
            "ITEMS_DATABASE_URL or DATABASE_URL must be configured for the Cloud deployment."
        )
    return value


items_database = ServiceDatabase(
    _required_database_url(),
    tables=[SQLModel.metadata.tables["items"]],
)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncGenerator[None, None]:
    try:
        items_database.init_database()
        migrate_legacy_item_owner(items_database.engine)
        yield
    finally:
        items_database.dispose()


app = FastAPI(title="Python App", lifespan=lifespan)
app.add_middleware(RateLimitMiddleware)
app.dependency_overrides[get_items_session] = items_database.get_session
app.include_router(items_router)
app.include_router(pandas_router)
app.include_router(machine_learning_router)
app.include_router(web_scraping_router)

frontend_dir = Path(__file__).resolve().parents[2] / "frontend"
app.mount(
    "/app",
    StaticFiles(directory=frontend_dir, html=True),
    name="frontend",
)


@app.get("/", include_in_schema=False)
def root() -> RedirectResponse:
    return RedirectResponse(url="/docs")



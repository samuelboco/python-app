import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import JSONResponse, Response

logger = logging.getLogger(__name__)

DEFAULT_SERVICE_URLS = {
    "auth": "http://auth-service:8000",
    "items": "http://items-service:8000",
    "data": "http://data-service:8000",
}
HOP_BY_HOP_HEADERS = {
    "connection",
    "content-encoding",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailer",
    "transfer-encoding",
    "upgrade",
}


def _service_for_path(path: str) -> str:
    if path == "items" or path.startswith("items/"):
        return "items"
    if path.startswith("auth/") or path.startswith("users/"):
        return "auth"
    return "data"


def create_app(
    service_urls: dict[str, str] | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
    urls = {
        name: os.getenv(f"{name.upper()}_SERVICE_URL", default)
        for name, default in DEFAULT_SERVICE_URLS.items()
    }
    if service_urls is not None:
        urls.update(service_urls)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(30.0), transport=transport, trust_env=False
        ) as client:
            app.state.service_client = client
            yield

    app = FastAPI(
        title="API Gateway",
        lifespan=lifespan,
        openapi_url=None,
        docs_url=None,
    )

    @app.get("/")
    def read_root() -> dict[str, str]:
        return {"message": "Hello World"}

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/docs", include_in_schema=False)
    
    def docs() -> Response:
        return get_swagger_ui_html(
            openapi_url="/openapi.json",
            title="API Gateway",
        )

    @app.get("/openapi.json", include_in_schema=False)
    async def openapi_json(request: Request) -> JSONResponse:
        schema: dict[str, object] = {
            "openapi": "3.1.0",
            "info": {"title": "API Gateway", "version": "0.1.0"},
            "paths": {},
            "components": {},
            "tags": [],
        }
        paths = schema["paths"]
        components = schema["components"]
        tags = schema["tags"]
        if not isinstance(paths, dict) or not isinstance(components, dict):
            raise RuntimeError("Invalid gateway OpenAPI schema state.")

        for service in ("auth", "items", "data"):
            try:
                upstream = await request.app.state.service_client.get(
                    f"{urls[service].rstrip('/')}/openapi.json"
                )
            except httpx.RequestError as error:
                logger.error("Could not retrieve %s OpenAPI schema: %s", service, error)
                raise HTTPException(
                    status_code=503,
                    detail=f"{service.capitalize()} service is unavailable",
                ) from error
            if upstream.status_code != 200:
                raise HTTPException(
                    status_code=503,
                    detail=f"{service.capitalize()} service OpenAPI is unavailable",
                )

            service_schema = upstream.json()
            paths.update(
                {
                    path: definition
                    for path, definition in service_schema.get("paths", {}).items()
                    if path != "/health"
                }
            )
            for name, definitions in service_schema.get("components", {}).items():
                components.setdefault(name, {}).update(definitions)
            for tag in service_schema.get("tags", []):
                if tag["name"] not in {item["name"] for item in tags}:
                    tags.append(tag)

        return JSONResponse(schema)

    @app.api_route(
        "/{path:path}",
        methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"],
    )
    async def proxy_request(path: str, request: Request) -> Response:
        service = _service_for_path(path)
        url = f"{urls[service].rstrip('/')}/{path}"
        if request.url.query:
            url = f"{url}?{request.url.query}"

        headers = {
            name: value
            for name, value in request.headers.items()
            if name.lower() not in HOP_BY_HOP_HEADERS | {"host", "content-length"}
        }
        try:
            upstream = await request.app.state.service_client.request(
                request.method,
                url,
                headers=headers,
                content=await request.body(),
            )
        except httpx.RequestError as error:
            logger.error("Request to %s service failed: %s", service, error)
            return Response(
                content=f"{service.capitalize()} service is unavailable",
                status_code=503,
                media_type="text/plain",
            )

        response_headers = {
            name: value
            for name, value in upstream.headers.items()
            if name.lower() not in HOP_BY_HOP_HEADERS | {"content-length"}
        }
        return Response(
            content=upstream.content,
            status_code=upstream.status_code,
            headers=response_headers,
        )

    return app


app = create_app()

import os
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient


def test_root(client: TestClient) -> None:
    redirect = client.get("/", follow_redirects=False)
    assert redirect.status_code == 307
    assert httpx.URL(redirect.headers["location"]).path == "/docs"

    response = client.get("/")
    assert response.status_code == 200
    assert response.url.path == "/docs"


def test_rate_limit() -> None:
    from python_app.rate_limit import RateLimitMiddleware

    app = FastAPI()
    app.add_middleware(
        RateLimitMiddleware,
        max_requests=2,
        window_seconds=60,
    )

    @app.get("/limited")
    def limited() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    with TestClient(app) as client:
        assert client.get("/limited").status_code == 200
        assert client.get("/limited").status_code == 200
        limited_response = client.get("/limited")
        assert limited_response.status_code == 429
        assert limited_response.json() == {
            "detail": "Rate limit exceeded. Try again later."
        }
        assert int(limited_response.headers["retry-after"]) >= 1
        assert client.get("/health").status_code == 200


def test_gateway_proxy() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "items-test"
        assert request.url.path == "/items"
        assert request.url.query == b"limit=5"
        assert request.headers["x-trace-id"] == "trace-123"
        return httpx.Response(200, json=[{"id": 1, "title": "Forwarded"}])

    transport = httpx.MockTransport(handler)
    app = _create_gateway_app(transport)
    with TestClient(app) as client:
        response = client.get(
            "/items?limit=5",
            headers={"X-Trace-ID": "trace-123"},
        )

    assert response.status_code == 200
    assert response.json() == [{"id": 1, "title": "Forwarded"}]


def test_gateway_openapi() -> None:
    service_paths = {
        "items-test": "/items",
        "data-test": "/ml/predict",
    }

    async def handler(request: httpx.Request) -> httpx.Response:
        path = service_paths[request.url.host]
        return httpx.Response(
            200,
            json={
                "openapi": "3.1.0",
                "info": {"title": request.url.host, "version": "0.1.0"},
                "paths": {path: {"post": {"responses": {}}}, "/health": {}},
                "components": {"schemas": {request.url.host: {}}},
                "tags": [{"name": request.url.host}],
            },
        )

    app = _create_gateway_app(httpx.MockTransport(handler))
    with TestClient(app) as client:
        response = client.get("/openapi.json")
        docs_response = client.get("/docs")

    assert response.status_code == 200
    schema = response.json()
    assert {"/items", "/ml/predict"}.issubset(schema["paths"])
    assert "/auth/token" not in schema["paths"]
    assert "/health" not in schema["paths"]
    assert len(schema["tags"]) == 2
    assert docs_response.status_code == 200
    assert "/openapi.json" in docs_response.text


def test_cloud_application(client: TestClient) -> None:
    from python_app.rate_limit import RateLimitMiddleware

    assert any(
        middleware.cls is RateLimitMiddleware for middleware in client.app.user_middleware
    )

    redirect = client.get("/", follow_redirects=False)
    assert redirect.status_code == 307
    assert redirect.headers["location"] == "/docs"

    frontend = client.get("/app/")
    assert frontend.status_code == 200
    assert "YOUR API WORKSPACE" in frontend.text
    assert "Create account" not in frontend.text
    script = client.get("/app/app.js")
    assert script.status_code == 200
    assert "/auth/" not in script.text
    assert "Authorization" not in script.text
    assert client.get("/app/styles.css").status_code == 200

    docs = client.get("/")
    assert docs.status_code == 200
    assert docs.url.path == "/docs"

    response = client.get("/openapi.json")
    assert response.status_code == 200
    paths = response.json()["paths"]
    assert {
        "/items",
        "/pandas/analyze",
        "/ml/train",
        "/scrape",
    }.issubset(paths)
    assert not any(
        path.startswith("/auth/") or path.startswith("/users") for path in paths
    )
    assert client.post("/auth/token", data={"username": "unused"}).status_code == 404
    assert client.get("/users/me").status_code == 404

    item = client.post(
        "/items",
        json={"title": "Cloud app item", "description": "Public shared item"},
    )
    assert item.status_code == 201
    assert item.json()["title"] == "Cloud app item"
    assert client.get("/items").json() == [item.json()]


def _create_gateway_app(transport: httpx.AsyncBaseTransport) -> FastAPI:
    from python_app.main import create_app

    return create_app(
        service_urls={
            "items": "http://items-test:8000",
            "data": "http://data-test:8000",
        },
        transport=transport,
    )


def test_items_database_schema() -> None:
    with closing(sqlite3.connect(os.environ["ITEMS_DATABASE_PATH"])) as items_db:
        items_tables = {
            row[0]
            for row in items_db.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        item_columns = {
            row[1] for row in items_db.execute("PRAGMA table_info(items)")
        }

    assert items_tables == {"items"}
    assert "user_id" not in item_columns


def test_postgresql_database_urls() -> None:
    from python_app.database import ServiceDatabase

    for url in (
        "postgres://user:password@localhost:5432/items",
        "postgresql://user:password@localhost:5432/items",
    ):
        database = ServiceDatabase(url, tables=[])
        try:
            assert database.engine.dialect.name == "postgresql"
            assert database.engine.dialect.driver == "psycopg"
        finally:
            database.dispose()


def test_cloud_database_url_configuration() -> None:
    from python_app.cloud_app import _required_database_url

    with patch.dict(os.environ, {"DATABASE_URL": "postgresql://shared/db"}, clear=True):
        assert _required_database_url() == "postgresql://shared/db"

    with patch.dict(
        os.environ,
        {
            "DATABASE_URL": "postgresql://shared/db",
            "ITEMS_DATABASE_URL": "postgresql://items/db",
        },
        clear=True,
    ):
        assert _required_database_url() == "postgresql://items/db"

    with patch.dict(os.environ, {}, clear=True):
        try:
            _required_database_url()
        except RuntimeError as error:
            assert "ITEMS_DATABASE_URL or DATABASE_URL" in str(error)
        else:
            raise AssertionError("A Cloud database URL must be required")


def test_legacy_item_owner_migration() -> None:
    from sqlalchemy import create_engine, inspect, text

    from python_app.items import migrate_legacy_item_owner

    with TemporaryDirectory(prefix="python-app-item-schema-test-") as temp_dir:
        database_path = Path(temp_dir) / "items.db"
        engine = create_engine(f"sqlite:///{database_path.as_posix()}")
        with engine.begin() as connection:
            connection.execute(
                text(
                    "CREATE TABLE items (id INTEGER PRIMARY KEY, title TEXT NOT NULL, "
                    "description TEXT NOT NULL, user_id INTEGER NOT NULL)"
                )
            )
            connection.execute(text("CREATE INDEX ix_items_user_id ON items (user_id)"))
            connection.execute(
                text(
                    "INSERT INTO items (id, title, description, user_id) "
                    "VALUES (1, 'Existing', 'Preserve this item', 7)"
                )
            )

        migrate_legacy_item_owner(engine)

        assert "user_id" not in {
            column["name"] for column in inspect(engine).get_columns("items")
        }
        with engine.begin() as connection:
            assert connection.execute(
                text("SELECT id, title, description FROM items")
            ).one() == (1, "Existing", "Preserve this item")
            connection.execute(
                text("INSERT INTO items (title, description) VALUES ('New', '')")
            )
        engine.dispose()


def test_legacy_database_migration() -> None:
    from python_app.migrate import migrate_items_database

    with TemporaryDirectory(prefix="python-app-migration-test-") as temp_dir:
        root = Path(temp_dir)
        source_path = root / "legacy.db"
        with closing(sqlite3.connect(source_path)) as source:
            with source:
                source.execute(
                    "CREATE TABLE users "
                    "(id INTEGER PRIMARY KEY, username TEXT, password_hash TEXT)"
                )
                source.execute(
                    "CREATE TABLE items "
                    "(id INTEGER PRIMARY KEY, title TEXT, description TEXT, user_id INTEGER)"
                )
                source.execute(
                    "INSERT INTO users VALUES (7, 'migrated-user', 'hashed-password')"
                )
                source.execute(
                    "INSERT INTO items VALUES (9, 'Saved item', 'From old database', 7)"
                )

        items_path = root / "items" / "items.db"
        assert migrate_items_database(source_path, items_path) == 1

        with closing(sqlite3.connect(items_path)) as items:
            assert items.execute(
                "SELECT id, title, description FROM items"
            ).fetchone() == (9, "Saved item", "From old database")
            columns = {row[1] for row in items.execute("PRAGMA table_info(items)")}
            assert "user_id" not in columns
        try:
            migrate_items_database(source_path, items_path)
        except ValueError as error:
            assert "already contains items rows" in str(error)
        else:
            raise AssertionError("Migration should not overwrite existing data")


def test_create_item(client: TestClient) -> None:
    response = client.post(
        "/items",
        json={"title": "Test item", "description": "Created by TestClient"},
    )
    assert response.status_code == 201
    assert response.json()["title"] == "Test item"
    assert response.json()["description"] == "Created by TestClient"


def test_list_items(client: TestClient) -> None:
    created_item = client.post(
        "/items",
        json={"title": "Listed item", "description": "Created by TestClient"},
    )
    assert created_item.status_code == 201

    response = client.get("/items")
    assert response.status_code == 200
    assert created_item.json() in response.json()


def test_update_and_delete_item(client: TestClient) -> None:
    created_item = client.post(
        "/items",
        json={"title": "Before update", "description": "Original description"},
    )
    assert created_item.status_code == 201
    item_id = created_item.json()["id"]

    updated_item = client.patch(
        f"/items/{item_id}",
        json={"title": "After update"},
    )
    assert updated_item.status_code == 200
    assert updated_item.json() == {
        "id": item_id,
        "title": "After update",
        "description": "Original description",
    }

    deleted_item = client.delete(
        f"/items/{item_id}",
    )
    assert deleted_item.status_code == 204

    missing_item = client.patch(
        f"/items/{item_id}",
        json={"description": "Missing"},
    )
    assert missing_item.status_code == 404


def test_analyze_csv(client: TestClient) -> None:
    response = client.post(
        "/pandas/analyze",
        files={
            "file": (
                "numbers.csv",
                "value,label\n1,one\n2,two\n",
                "text/csv",
            )
        },
    )
    assert response.status_code == 200
    assert response.json()["rows"] == 2
    assert response.json()["columns"] == ["value", "label"]

    response = client.post(
        "/pandas/analyze",
        files={"file": ("empty.csv", "", "text/csv")},
    )
    assert response.status_code == 400


def test_pandas_numeric_stats(client: TestClient) -> None:
    response = client.post(
        "/pandas/numeric-stats",
        files={
            "file": (
                "numbers.csv",
                "value,constant,label\n1,7,a\n3,7,b\n",
                "text/csv",
            )
        },
    )
    assert response.status_code == 200
    assert response.json() == {
        "rows": 2,
        "numeric_stats": {
            "value": {
                "mean": 2.0,
                "median": 2.0,
                "std_dev": 1.0,
                "min": 1.0,
                "max": 3.0,
            },
            "constant": {
                "mean": 7.0,
                "median": 7.0,
                "std_dev": 0.0,
                "min": 7.0,
                "max": 7.0,
            },
        },
    }


def test_pandas_normalize(client: TestClient) -> None:
    response = client.post(
        "/pandas/normalize",
        files={
            "file": (
                "numbers.csv",
                "value,constant,label\n1,7,a\n3,7,b\n,7,c\n",
                "text/csv",
            )
        },
    )
    assert response.status_code == 200
    assert response.json() == {
        "rows": 3,
        "columns": ["value", "constant", "label"],
        "data": [
            {"value": 0.0, "constant": 0.0, "label": "a"},
            {"value": 1.0, "constant": 0.0, "label": "b"},
            {"value": None, "constant": 0.0, "label": "c"},
        ],
    }


def test_machine_learning_linear_regression(client: TestClient) -> None:
    response = client.post(
        "/ml/train",
        json={"features": [[1], [2], [3]], "targets": [3, 5, 7]},
    )
    assert response.status_code == 200
    assert abs(response.json()["intercept"] - 1.0) < 1e-10
    assert abs(response.json()["coefficients"][0] - 2.0) < 1e-10

    response = client.post("/ml/predict", json={"features": [[4], [5]]})
    assert response.status_code == 200
    predictions = response.json()["predictions"]
    assert all(
        abs(actual - expected) < 1e-10
        for actual, expected in zip(predictions, [9.0, 11.0])
    )

    response = client.post("/ml/predict", json={"features": [[4, 5]]})
    assert response.status_code == 422


def test_web_scraping(client: TestClient) -> None:
    html = (
        "<html><head><title> Example Page </title></head><body>"
        "<h1>Welcome</h1><a href='/about'>About us</a>"
        "<a href='javascript:alert(1)'>Ignored</a></body></html>"
    )
    with (
        patch(
            "python_app.web_scraping_api.validate_public_url",
            return_value="https://example.com/",
        ),
        patch(
            "python_app.web_scraping_api.fetch_html",
            return_value=(html, "https://example.com/"),
        ),
    ):
        response = client.post("/scrape", json={"url": "https://example.com"})

    assert response.status_code == 200
    assert response.json() == {
        "url": "https://example.com/",
        "title": "Example Page",
        "headings": ["Welcome"],
        "links": [{"text": "About us", "url": "https://example.com/about"}],
    }

    response = client.post("/scrape", json={"url": "http://127.0.0.1"})
    assert response.status_code == 422


def main() -> None:
    with TemporaryDirectory(prefix="python-app-test-client-") as temp_dir:
        data_dir = Path(temp_dir)
        os.environ["ITEMS_DATABASE_PATH"] = str(data_dir / "items.db")
        os.environ["DATABASE_URL"] = (
            f"sqlite:///{(data_dir / 'cloud-items.db').as_posix()}"
        )
        os.environ.pop("ITEMS_DATABASE_URL", None)

        from python_app.main import app as gateway_app
        from python_app.cloud_app import app as cloud_app
        from python_app.services.data_service import app as data_app
        from python_app.services.items_service import app as items_app

        with (
            TestClient(gateway_app) as gateway_client,
            TestClient(cloud_app) as cloud_client,
            TestClient(items_app) as items_client,
            TestClient(data_app) as data_client,
        ):
            tests = (
                ("root", lambda: test_root(gateway_client)),
                ("rate_limit", test_rate_limit),
                ("gateway_proxy", test_gateway_proxy),
                ("gateway_openapi", test_gateway_openapi),
                ("cloud_application", lambda: test_cloud_application(cloud_client)),
                ("items_database_schema", test_items_database_schema),
                ("postgresql_database_urls", test_postgresql_database_urls),
                (
                    "cloud_database_url_configuration",
                    test_cloud_database_url_configuration,
                ),
                ("legacy_item_owner_migration", test_legacy_item_owner_migration),
                ("legacy_database_migration", test_legacy_database_migration),
                ("create_item", lambda: test_create_item(items_client)),
                ("list_items", lambda: test_list_items(items_client)),
                (
                    "update_and_delete_item",
                    lambda: test_update_and_delete_item(items_client),
                ),
                ("analyze_csv", lambda: test_analyze_csv(data_client)),
                (
                    "pandas_numeric_stats",
                    lambda: test_pandas_numeric_stats(data_client),
                ),
                (
                    "pandas_normalize",
                    lambda: test_pandas_normalize(data_client),
                ),
                (
                    "machine_learning_linear_regression",
                    lambda: test_machine_learning_linear_regression(data_client),
                ),
                ("web_scraping", lambda: test_web_scraping(data_client)),
            )
            for name, test in tests:
                test()
                print(f"Passed: {name}")

    print("All microservice API checks passed.")


if __name__ == "__main__":
    main()

import os
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient


def register_user(client: TestClient) -> tuple[str, str]:
    username = f"test_client_{uuid4().hex}"
    password = "test-client-password"
    response = client.post(
        "/auth/register",
        json={"username": username, "password": password},
    )
    assert response.status_code == 201
    return username, password


def authenticated_headers(
    client: TestClient, username: str, password: str
) -> dict[str, str]:
    response = client.post(
        "/auth/token",
        data={"username": username, "password": password},
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_root(client: TestClient) -> None:
    redirect = client.get("/", follow_redirects=False)
    assert redirect.status_code == 307
    assert httpx.URL(redirect.headers["location"]).path == "/docs"

    response = client.get("/")
    assert response.status_code == 200
    assert response.url.path == "/docs"


def test_gateway_proxy() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "items-test"
        assert request.url.path == "/items"
        assert request.url.query == b"limit=5"
        assert request.headers["authorization"] == "Bearer test-token"
        return httpx.Response(200, json=[{"id": 1, "title": "Forwarded"}])

    transport = httpx.MockTransport(handler)
    app = _create_gateway_app(transport)
    with TestClient(app) as client:
        response = client.get(
            "/items?limit=5",
            headers={"Authorization": "Bearer test-token"},
        )

    assert response.status_code == 200
    assert response.json() == [{"id": 1, "title": "Forwarded"}]


def test_gateway_openapi() -> None:
    service_paths = {
        "auth-test": "/auth/token",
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
    assert {"/auth/token", "/items", "/ml/predict"}.issubset(schema["paths"])
    assert "/health" not in schema["paths"]
    assert len(schema["tags"]) == 3
    assert docs_response.status_code == 200
    assert "/openapi.json" in docs_response.text


def test_cloud_application(client: TestClient) -> None:
    redirect = client.get("/", follow_redirects=False)
    assert redirect.status_code == 307
    assert redirect.headers["location"] == "/docs"

    frontend = client.get("/app/")
    assert frontend.status_code == 200
    assert "YOUR API WORKSPACE" in frontend.text
    assert client.get("/app/app.js").status_code == 200
    assert client.get("/app/styles.css").status_code == 200

    docs = client.get("/")
    assert docs.status_code == 200
    assert docs.url.path == "/docs"

    response = client.get("/openapi.json")
    assert response.status_code == 200
    paths = response.json()["paths"]
    assert {
        "/auth/register",
        "/items",
        "/pandas/analyze",
        "/ml/train",
        "/scrape",
    }.issubset(paths)

    username, password = register_user(client)
    headers = authenticated_headers(client, username, password)
    item = client.post(
        "/items",
        json={"title": "Cloud app item", "description": "Uses the items database"},
        headers=headers,
    )
    assert item.status_code == 201
    assert item.json()["title"] == "Cloud app item"


def _create_gateway_app(transport: httpx.AsyncBaseTransport) -> FastAPI:
    from python_app.main import create_app

    return create_app(
        service_urls={
            "auth": "http://auth-test:8000",
            "items": "http://items-test:8000",
            "data": "http://data-test:8000",
        },
        transport=transport,
    )


def test_service_database_isolation() -> None:
    with closing(sqlite3.connect(os.environ["AUTH_DATABASE_PATH"])) as auth_db:
        auth_tables = {
            row[0]
            for row in auth_db.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
    with closing(sqlite3.connect(os.environ["ITEMS_DATABASE_PATH"])) as items_db:
        items_tables = {
            row[0]
            for row in items_db.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }

    assert "users" in auth_tables
    assert "items" not in auth_tables
    assert "items" in items_tables
    assert "users" not in items_tables


def test_postgresql_database_urls() -> None:
    from python_app.database import ServiceDatabase

    for url in (
        "postgres://user:password@localhost:5432/auth",
        "postgresql://user:password@localhost:5432/auth",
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
        assert _required_database_url("AUTH_DATABASE_URL") == "postgresql://shared/db"

    with patch.dict(
        os.environ,
        {
            "DATABASE_URL": "postgresql://shared/db",
            "AUTH_DATABASE_URL": "postgresql://auth/db",
        },
        clear=True,
    ):
        assert _required_database_url("AUTH_DATABASE_URL") == "postgresql://auth/db"


def test_legacy_database_migration() -> None:
    from python_app.migrate import migrate_shared_database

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

        auth_path = root / "auth" / "auth.db"
        items_path = root / "items" / "items.db"
        assert migrate_shared_database(source_path, auth_path, items_path) == (1, 1)

        with closing(sqlite3.connect(auth_path)) as auth:
            assert auth.execute(
                "SELECT id, username, password_hash FROM users"
            ).fetchone() == (7, "migrated-user", "hashed-password")
        with closing(sqlite3.connect(items_path)) as items:
            assert items.execute(
                "SELECT id, title, description, user_id FROM items"
            ).fetchone() == (9, "Saved item", "From old database", 7)
        try:
            migrate_shared_database(source_path, auth_path, items_path)
        except ValueError as error:
            assert "already contains users rows" in str(error)
        else:
            raise AssertionError("Migration should not overwrite existing data")


def test_register_user(auth_client: TestClient) -> None:
    username, password = register_user(auth_client)
    response = auth_client.post(
        "/auth/register",
        json={"username": username, "password": password},
    )
    assert response.status_code == 409


def test_username_case_insensitivity(auth_client: TestClient) -> None:
    username, password = register_user(auth_client)
    duplicate = auth_client.post(
        "/auth/register",
        json={"username": username.swapcase(), "password": password},
    )
    login = auth_client.post(
        "/auth/token",
        data={"username": username.swapcase(), "password": password},
    )

    assert duplicate.status_code == 409
    assert login.status_code == 200


def test_login(auth_client: TestClient) -> None:
    username, password = register_user(auth_client)
    response = auth_client.post(
        "/auth/token",
        data={"username": username, "password": password},
    )
    assert response.status_code == 200
    assert response.json()["token_type"] == "bearer"
    assert response.json()["access_token"]


def test_read_current_user(auth_client: TestClient) -> None:
    response = auth_client.get("/users/me")
    assert response.status_code == 401

    username, password = register_user(auth_client)
    headers = authenticated_headers(auth_client, username, password)
    response = auth_client.get("/users/me", headers=headers)
    assert response.status_code == 200
    assert response.json()["username"] == username
    assert "password" not in response.json()


def test_create_item(
    auth_client: TestClient, items_client: TestClient
) -> None:
    username, password = register_user(auth_client)
    headers = authenticated_headers(auth_client, username, password)
    response = items_client.post(
        "/items",
        json={"title": "Test item", "description": "Created by TestClient"},
        headers=headers,
    )
    assert response.status_code == 201
    assert response.json()["title"] == "Test item"
    assert response.json()["description"] == "Created by TestClient"


def test_list_items(auth_client: TestClient, items_client: TestClient) -> None:
    username, password = register_user(auth_client)
    headers = authenticated_headers(auth_client, username, password)
    created_item = items_client.post(
        "/items",
        json={"title": "Listed item", "description": "Created by TestClient"},
        headers=headers,
    )
    assert created_item.status_code == 201

    response = items_client.get("/items", headers=headers)
    assert response.status_code == 200
    assert response.json() == [created_item.json()]


def test_update_and_delete_item(
    auth_client: TestClient, items_client: TestClient
) -> None:
    username, password = register_user(auth_client)
    headers = authenticated_headers(auth_client, username, password)
    created_item = items_client.post(
        "/items",
        json={"title": "Before update", "description": "Original description"},
        headers=headers,
    )
    assert created_item.status_code == 201
    item_id = created_item.json()["id"]

    updated_item = items_client.patch(
        f"/items/{item_id}",
        json={"title": "After update"},
        headers=headers,
    )
    assert updated_item.status_code == 200
    assert updated_item.json() == {
        "id": item_id,
        "title": "After update",
        "description": "Original description",
    }

    deleted_item = items_client.delete(
        f"/items/{item_id}",
        headers=headers,
    )
    assert deleted_item.status_code == 204

    missing_item = items_client.patch(
        f"/items/{item_id}",
        json={"description": "Missing"},
        headers=headers,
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
        os.environ["SECRET_KEY"] = "test-secret-key-for-microservices-123456"
        os.environ["AUTH_DATABASE_PATH"] = str(data_dir / "auth.db")
        os.environ["ITEMS_DATABASE_PATH"] = str(data_dir / "items.db")
        os.environ["AUTH_DATABASE_URL"] = (
            f"sqlite:///{(data_dir / 'auth.db').as_posix()}"
        )
        os.environ["ITEMS_DATABASE_URL"] = (
            f"sqlite:///{(data_dir / 'items.db').as_posix()}"
        )

        from python_app.main import app as gateway_app
        from python_app.cloud_app import app as cloud_app
        from python_app.services.auth_service import app as auth_app
        from python_app.services.data_service import app as data_app
        from python_app.services.items_service import app as items_app

        with (
            TestClient(gateway_app) as gateway_client,
            TestClient(cloud_app) as cloud_client,
            TestClient(auth_app) as auth_client,
            TestClient(items_app) as items_client,
            TestClient(data_app) as data_client,
        ):
            tests = (
                ("root", lambda: test_root(gateway_client)),
                ("gateway_proxy", test_gateway_proxy),
                ("gateway_openapi", test_gateway_openapi),
                ("cloud_application", lambda: test_cloud_application(cloud_client)),
                ("service_database_isolation", test_service_database_isolation),
                ("postgresql_database_urls", test_postgresql_database_urls),
                (
                    "cloud_database_url_configuration",
                    test_cloud_database_url_configuration,
                ),
                ("legacy_database_migration", test_legacy_database_migration),
                ("register_user", lambda: test_register_user(auth_client)),
                (
                    "username_case_insensitivity",
                    lambda: test_username_case_insensitivity(auth_client),
                ),
                ("login", lambda: test_login(auth_client)),
                ("read_current_user", lambda: test_read_current_user(auth_client)),
                (
                    "create_item",
                    lambda: test_create_item(auth_client, items_client),
                ),
                ("list_items", lambda: test_list_items(auth_client, items_client)),
                (
                    "update_and_delete_item",
                    lambda: test_update_and_delete_item(auth_client, items_client),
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

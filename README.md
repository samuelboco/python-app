# python-app

FastAPI application organized as a small microservice system.

## Microservice architecture

For local Docker Compose deployments, the public API is served through a
gateway on port 8000. It routes requests to three independently runnable
services:

- **Auth service** owns registration, login, and `/users/me`, with its own
  database (SQLite by default).
- **Items service** owns `/items` and its own database (SQLite by default). It
  validates signed auth tokens locally instead of querying the auth service.
- **Data service** owns the pandas, machine-learning, and web-scraping APIs.

The auth and items services share only the JWT signing secret. Their database
files and schemas are independent.

For FastAPI Cloud, `python_app.cloud_app:app` serves the API routers directly in
one Cloud app. Auth and items can share a PostgreSQL database or use separate
databases. This avoids needing Cloud deployments to reach Compose-only service
hostnames.

### Use PostgreSQL

The auth and items services accept `AUTH_DATABASE_URL` and
`ITEMS_DATABASE_URL`, respectively. Set them to SQLAlchemy PostgreSQL URLs to
use PostgreSQL instead of the default SQLite files. For example, with
PostgreSQL reachable from the containers at `db.example.com` (replace this
hostname with your database host):

```bash
export AUTH_DATABASE_URL="postgresql+psycopg://app:password@db.example.com:5432/auth"
export ITEMS_DATABASE_URL="postgresql+psycopg://app:password@db.example.com:5432/items"
docker compose up --build -d
```

Create the `auth` and `items` databases and PostgreSQL user before starting the
services. Keep credentials out of source control; percent-encode reserved
characters in URL credentials. `AUTH_DATABASE_PATH` and `ITEMS_DATABASE_PATH`
remain available as SQLite fallbacks.

### Deploy to FastAPI Cloud

The Cloud entrypoint is configured in `pyproject.toml`. In the FastAPI Cloud
dashboard, configure the following environment variables before deploying:

- `SECRET_KEY`: a random secret of at least 32 characters; mark it as secret.
- `DATABASE_URL`: Prisma's direct PostgreSQL connection URL; mark it as secret.

The same database URL is used for both auth and items, which create separate
tables in that database. Use Prisma's direct PostgreSQL URL (the `postgres://`
or `postgresql://` connection string, not a Prisma Accelerate `prisma://` URL).
The app's PostgreSQL driver handles either standard scheme. If you prefer
separate databases, set `AUTH_DATABASE_URL` and `ITEMS_DATABASE_URL` instead;
either service-specific variable overrides `DATABASE_URL`. Percent-encode
reserved characters in URL credentials. Then deploy from the project directory:

```bash
uv run fastapi deploy
```

The interactive frontend is available at `/app/`; `/` continues to redirect to
the API documentation at `/docs`.

The Cloud app requires both database URLs and does not silently fall back to
local SQLite files. Docker Compose remains available for running the
split-service topology locally.

## Quick Start

Run the services locally with Docker Compose from this directory. In Ubuntu,
generate a development JWT secret and start the stack:

```bash
export SECRET_KEY="$(python3 -c "import secrets; print(secrets.token_hex(32))")"
docker compose up --build -d
```

The gateway is available at http://localhost:8000 and its OpenAPI docs at
http://localhost:8000/docs. Compose persists auth and items data under `data`.
Stop the stack with `docker compose down`; persisted data remains.

### Test all APIs

Run the standalone service and gateway checks:

```bash
uv run python test_client.py
```

Tests use temporary databases and a mocked gateway transport.

## Manage items

All item endpoints require a bearer access token. Items are scoped to the
authenticated user; attempting to update or delete another user's item returns
HTTP 404. Replace `YOUR_TOKEN` below with the access token obtained from
`POST /auth/token`.

Create an item with `POST /items`:

```bash
curl -X POST http://localhost:8000/items \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"title":"Shopping list","description":"Milk and bread"}'
```

List your items with `GET /items`:

```bash
curl http://localhost:8000/items \
  -H "Authorization: Bearer YOUR_TOKEN"
```

Update one or both fields with `PATCH /items/{item_id}`. `PUT` is also
supported with the same partial-update behavior. Titles must be 1–200
characters; descriptions can be up to 2,000 characters:

```bash
curl -X PATCH http://localhost:8000/items/1 \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"title":"Updated shopping list"}'
```

Delete an item with `DELETE /items/{item_id}`. A successful deletion returns
HTTP 204 with no response body:

```bash
curl -X DELETE http://localhost:8000/items/1 \
  -H "Authorization: Bearer YOUR_TOKEN"
```

## Analyze a CSV with pandas

Send a CSV file as multipart form data to `POST /pandas/analyze`:

```bash
curl -X POST http://localhost:8000/pandas/analyze \
  -F "file=@data.csv"
```

The response contains the number of rows, column names, up to five preview rows,
and descriptive statistics for numeric columns. Empty files and CSV input that
pandas cannot parse return HTTP 400.

## Additional pandas and NumPy endpoints

`POST /pandas/numeric-stats` returns the mean, median, population standard
deviation, minimum, and maximum for each numeric CSV column:

```bash
curl -X POST http://localhost:8000/pandas/numeric-stats \
  -F "file=@data.csv"
```

`POST /pandas/normalize` scales each numeric column to the 0–1 range and
returns the transformed rows. Constant-valued columns become 0, and missing
values remain null:

```bash
curl -X POST http://localhost:8000/pandas/normalize \
  -F "file=@data.csv"
```

## Simple machine-learning API

Train a linear regression model by sending feature rows and their target values
to `POST /ml/train`:

```bash
curl -X POST http://localhost:8000/ml/train \
  -H "Content-Type: application/json" \
  -d '{"features":[[1],[2],[3]],"targets":[3,5,7]}'
```

Predict target values with `POST /ml/predict`:

```bash
curl -X POST http://localhost:8000/ml/predict \
  -H "Content-Type: application/json" \
  -d '{"features":[[4],[5]]}'
```

The trained model is kept in memory in the running process and is lost when the
app restarts. Each prediction row must use the same number of features used
during training.

## Simple web-scraping API

Send a public webpage URL to `POST /scrape` to retrieve its title, `h1`
headings, and up to 20 links:

```bash
curl -X POST http://localhost:8000/scrape \
  -H "Content-Type: application/json" \
  -d '{"url":"https://example.com"}'
```

Only public HTTP(S) hosts are allowed. Redirects are not followed, and requests
have a 10-second timeout and a 1 MB HTML response limit.

## Deploy to Kubernetes

Build and publish `python-app-microservices:local` to a registry accessible by
the cluster, or load that image into a local cluster. Create a JWT secret, then
apply the manifests:

```bash
SECRET="$(python3 -c "import secrets; print(secrets.token_hex(32))")"
docker build -t python-app-microservices:local .
kubectl create secret generic app-secrets --from-literal="jwt-secret=$SECRET"
kubectl apply -f k8s/microservices.yaml
```

The manifests create individual services, persistent claims for auth and item
databases, and a load-balanced gateway. The data service has one replica because
its trained model is currently held in process memory.

To use PostgreSQL in Kubernetes, set `AUTH_DATABASE_URL` and
`ITEMS_DATABASE_URL` and create the optional database URL secret before applying
the manifests:

```bash
kubectl create secret generic database-urls \
  --from-literal="auth=$AUTH_DATABASE_URL" \
  --from-literal="items=$ITEMS_DATABASE_URL"
```

## Migrating an existing database

The previous app stored users and items together in `app.db`. Back up that file
and stop the old app before migrating. The migration command copies records
into the separate Compose database paths and refuses to overwrite non-empty
destinations:

```bash
uv run python -m python_app.migrate --source app.db
```

The original `app.db` is left untouched. For Kubernetes, use explicit
`--auth` and `--items` paths and transfer the resulting files to their
respective persistent volumes before starting the services.

## Project Structure

- `src/python_app/main.py` - Your FastAPI application
- `src/python_app/services/` - Auth, items, and data service entrypoints
- `src/python_app/security.py` - Shared JWT verification
- `src/python_app/service_factory.py` - Service app and health endpoint setup
- `src/python_app/data_science.py` - CSV analysis and NumPy endpoints
- `src/python_app/machine_learning_api.py` - Linear regression train/predict API
- `src/python_app/web_scraping_api.py` - Bounded public webpage scraping API
- `docker-compose.yml` - Local multi-container stack
- `k8s/microservices.yaml` - Kubernetes deployments and services
- `pyproject.toml` - Project dependencies

## Learn More

- [FastAPI Documentation](https://fastapi.tiangolo.com)

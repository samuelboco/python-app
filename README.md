# python-app

FastAPI application organized as a small microservice system.

## Microservice architecture

For local Docker Compose deployments, the public API is served through a
gateway on port 8000. It routes requests to two independently runnable
services:

- **Items service** owns `/items` and its database (SQLite by default). Items
  are shared and the endpoints are public.
- **Data service** owns the pandas, machine-learning, and web-scraping APIs.

For FastAPI Cloud, `python_app.cloud_app:app` serves the API routers directly in
one Cloud app. This avoids needing Cloud deployments to reach Compose-only
service hostnames.

### Use PostgreSQL

The items service accepts `ITEMS_DATABASE_URL`. Set it to a SQLAlchemy
PostgreSQL URL to use PostgreSQL instead of the default SQLite file. For
example, with PostgreSQL reachable from the containers at `db.example.com`
(replace this hostname with your database host):

```bash
export ITEMS_DATABASE_URL="postgresql+psycopg://app:password@db.example.com:5432/items"
docker compose up --build -d
```

Create the `items` database and PostgreSQL user before starting the services.
Keep credentials out of source control and percent-encode reserved characters
in URL credentials. `ITEMS_DATABASE_PATH` remains available as a SQLite
fallback.

### Deploy to FastAPI Cloud

The Cloud entrypoint is configured in `pyproject.toml`. In the FastAPI Cloud
dashboard, configure the following environment variables before deploying:

- `DATABASE_URL`: Prisma's direct PostgreSQL connection URL; mark it as secret.

Use Prisma's direct PostgreSQL URL (the `postgres://` or `postgresql://`
connection string, not a Prisma Accelerate `prisma://` URL). The PostgreSQL
driver handles either standard scheme. `ITEMS_DATABASE_URL` can be used instead
of `DATABASE_URL`. Percent-encode reserved characters in URL credentials. Then
deploy from the project directory:

```bash
uv run fastapi deploy
```

The interactive frontend is available at `/app/`; `/` continues to redirect to
the API documentation at `/docs`.

The Cloud app requires a database URL and does not silently fall back to a
local SQLite file. Docker Compose remains available for running the
split-service topology locally.

### Rate limiting

The Cloud app and API gateway allow up to 60 API requests per client IP in a
rolling 60-second window. Excess requests receive HTTP 429 with a `Retry-After`
header. Health checks, docs, and frontend assets are excluded. Limits are
in-memory per process; deployments running multiple workers or replicas should
also enforce a shared limit at their gateway or use a shared rate-limit store.

## Quick Start

Run the services locally with Docker Compose from this directory:

```bash
docker compose up --build -d
```

The gateway is available at http://localhost:8000 and its OpenAPI docs at
http://localhost:8000/docs. Compose persists items data under `data`.
Stop the stack with `docker compose down`; persisted data remains.

### Test all APIs

Run the standalone service and gateway checks:

```bash
uv run python test_client.py
```

Tests use temporary databases and a mocked gateway transport.

## Manage items

Items are shared: anyone who can reach the API can list, create, update, and
delete them. Do not expose this deployment to untrusted users without adding
another access-control layer.

Create an item with `POST /items`:

```bash
curl -X POST http://localhost:8000/items \
  -H "Content-Type: application/json" \
  -d '{"title":"Shopping list","description":"Milk and bread"}'
```

List the shared items with `GET /items`:

```bash
curl http://localhost:8000/items
```

Update one or both fields with `PATCH /items/{item_id}`. `PUT` is also
supported with the same partial-update behavior. Titles must be 1–200
characters; descriptions can be up to 2,000 characters:

```bash
curl -X PATCH http://localhost:8000/items/1 \
  -H "Content-Type: application/json" \
  -d '{"title":"Updated shopping list"}'
```

Delete an item with `DELETE /items/{item_id}`. A successful deletion returns
HTTP 204 with no response body:

```bash
curl -X DELETE http://localhost:8000/items/1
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
the cluster, or load that image into a local cluster, then apply the manifests:

```bash
docker build -t python-app-microservices:local .
kubectl apply -f k8s/microservices.yaml
```

The manifests create individual services, a persistent claim for the items
database, and a load-balanced gateway. The data service has one replica because
its trained model is currently held in process memory.

To use PostgreSQL in Kubernetes, set `ITEMS_DATABASE_URL` and create the
optional database URL secret before applying the manifests:

```bash
kubectl create secret generic database-urls \
  --from-literal="items=$ITEMS_DATABASE_URL"
```

## Migrating an existing database

The previous app stored users and items together in `app.db`. Back up that file
and stop the old app before migrating. The migration command copies items into
the Compose items database and refuses to overwrite a non-empty destination:

```bash
uv run python -m python_app.migrate --source app.db --items data/items/items.db
```

The original `app.db` is left untouched. Legacy `user_id` ownership is removed
from the migrated items; existing items are retained and become part of the
shared list.

## Project Structure

- `src/python_app/main.py` - Your FastAPI application
- `src/python_app/services/` - Items and data service entrypoints
- `src/python_app/service_factory.py` - Service app and health endpoint setup
- `src/python_app/data_science.py` - CSV analysis and NumPy endpoints
- `src/python_app/machine_learning_api.py` - Linear regression train/predict API
- `src/python_app/web_scraping_api.py` - Bounded public webpage scraping API
- `docker-compose.yml` - Local multi-container stack
- `k8s/microservices.yaml` - Kubernetes deployments and services
- `pyproject.toml` - Project dependencies

## Learn More

- [FastAPI Documentation](https://fastapi.tiangolo.com)

FROM python:3.14-slim

WORKDIR /app

RUN pip install --no-cache-dir uv

COPY pyproject.toml uv.lock README.md ./
COPY src ./src
COPY frontend ./frontend

RUN uv sync --locked --no-dev

ENV PATH="/app/.venv/bin:${PATH}"

EXPOSE 8000 8080

CMD ["uvicorn", "python_app.main:app", "--host", "0.0.0.0", "--port", "8080"]

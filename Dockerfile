# Image for the web and worker processes. The web process also serves the built React app.
FROM node:26-slim AS frontend
WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend ./
RUN npm run build

FROM python:3.12-slim

RUN pip install --no-cache-dir uv
WORKDIR /app
ENV UV_PROJECT_ENVIRONMENT=/opt/venv UV_COMPILE_BYTECODE=1 UV_PYTHON_DOWNLOADS=never

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev
COPY app ./app
COPY --from=frontend /frontend/dist ./frontend/dist

ENV PATH=/opt/venv/bin:$PATH PYTHONUNBUFFERED=1
USER nobody
CMD ["python", "-m", "app.web"]

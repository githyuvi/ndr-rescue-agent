# Image for the web and worker processes. The frontend build stage is added with the frontend.
FROM python:3.12-slim

RUN pip install --no-cache-dir uv
WORKDIR /app
ENV UV_PROJECT_ENVIRONMENT=/opt/venv UV_COMPILE_BYTECODE=1 UV_PYTHON_DOWNLOADS=never

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev
COPY app ./app

ENV PATH=/opt/venv/bin:$PATH PYTHONUNBUFFERED=1
USER nobody
CMD ["python", "-m", "app.web"]

FROM node:22-alpine AS pdf-assets
WORKDIR /assets
RUN npm install --no-audit --no-fund marked@18.1.2 katex@0.19.1

FROM python:3.12-slim AS dependencies

WORKDIR /app

RUN pip install --no-cache-dir poetry

COPY pyproject.toml poetry.lock* ./

RUN poetry config virtualenvs.create false && \
    poetry install --no-root --only main

ENV PYTHONPATH=/app

RUN useradd -u 1000 -m --no-log-init appuser

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]

FROM dependencies AS runtime
COPY . .
USER 1000:1000

FROM dependencies AS pdf-api
RUN apt-get update && apt-get install -y --no-install-recommends chromium fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*
COPY --from=pdf-assets /assets/node_modules/marked/lib /opt/note-pdf/marked
COPY --from=pdf-assets /assets/node_modules/katex/dist /opt/note-pdf/katex
COPY . .
USER 1000:1000

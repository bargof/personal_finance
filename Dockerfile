# La app en un contenedor: la misma imagen sirve la web y la API.
# Cuál de las dos corre lo decide `command` en compose.yaml.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH=/app/src

# tzdata: sin ella el contenedor vive en UTC y «hoy» cambia a las 6 p. m.
RUN apt-get update \
    && apt-get install -y --no-install-recommends tzdata \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Las dependencias aparte del código: cambiar una página no las reinstala.
COPY pyproject.toml poetry.lock ./
RUN pip install --no-cache-dir "poetry>=2,<3" \
    && poetry config virtualenvs.create false \
    && poetry install --only main --no-root --no-interaction --no-cache \
    && pip uninstall -y poetry

COPY .streamlit ./.streamlit
COPY app.py ./
COPY scripts ./scripts
COPY src ./src

RUN useradd --uid 1000 --create-home finanzas \
    && mkdir -p data logs \
    && chown finanzas data logs
USER finanzas

EXPOSE 8501 8000

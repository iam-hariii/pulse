FROM python:3.11-alpine
RUN apk upgrade --no-cache && python -m pip install --no-cache-dir --upgrade pip setuptools
WORKDIR /app
COPY pyproject.toml LICENSE NOTICE ./
COPY src/ src/
COPY scripts/ scripts/
COPY frontend/ frontend/
RUN pip install --no-cache-dir --only-binary=:all: ".[stream]" "gunicorn>=23,<27" && \
    pip check && python -c "from google.cloud import pubsub_v1" && \
    python -m scripts.synthetic_demo && python -m scripts.run_simulation && \
    python -m scripts.run_simulation --incident && python -m scripts.build && \
    chown -R 10001:10001 data/generated
ENV PYTHONDONTWRITEBYTECODE=1
USER 10001:10001
CMD ["gunicorn","--bind=0.0.0.0:8765","--workers=1","--access-logfile=-","pulse.api:create_app()"]

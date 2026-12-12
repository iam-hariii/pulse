FROM python:3.11-slim
# Pick up security updates published after the base image was built.
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get upgrade -y --no-install-recommends && \
    apt-get clean && rm -rf /var/lib/apt/lists/*
RUN python -m pip install --no-cache-dir --upgrade setuptools
WORKDIR /app
COPY pyproject.toml ./
COPY src/ src/
COPY scripts/ scripts/
COPY frontend/ frontend/
COPY fixtures/sample.zip /tmp/sample.zip
RUN pip install --no-cache-dir . "google-cloud-pubsub>=2.21,<3" "gunicorn>=23,<27" && python -m zipfile -e /tmp/sample.zip . && python -m scripts.build && chown -R 10001:10001 data/generated
ENV PYTHONDONTWRITEBYTECODE=1
USER 10001:10001
CMD ["gunicorn","--bind=0.0.0.0:8765","--workers=1","--access-logfile=-","pulse.api:create_app()"]

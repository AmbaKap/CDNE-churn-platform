# Pipeline image: Python + dependencies + the Scripts/ code.
# Built by Docker/docker-compose.yml with the repository root as build context.
FROM mirror.gcr.io/library/python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    MPLBACKEND=Agg

WORKDIR /app

COPY Docker/requirements.txt /tmp/requirements.txt
RUN pip install -r /tmp/requirements.txt

# Code is baked in so the image also runs on its own (e.g. as a Cloud Run job);
# docker-compose additionally mounts the repository so outputs land on the host.
COPY Scripts/ Scripts/
COPY BI/ BI/
RUN mkdir -p data/raw data/clean Docs/profiling

CMD ["python", "Scripts/run_pipeline.py"]

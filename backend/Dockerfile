# Two images from one file (feuille de route n° 5, phase 2):
#   target "app"    — API, scheduler, migrations, restore: no Whisper, no diarization;
#   target "worker" — worker and live service: transcription, diarization and its models.
# Without a target, Docker builds the last stage, "worker".
FROM python:3.12-slim AS system

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

# ffmpeg: durations at import, audio extraction, clips (API and worker).
# fonts-dejavu-core: every accent and symbol in the PDF reports (n°20).
# postgresql-client: pg_dump / pg_restore of the backups (n°13); Debian trixie
# ships version 17, the server's.
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg curl fonts-dejavu-core postgresql-client && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

FROM system AS worker-deps
# Speaker diarization models (n°8), fetched and checksum-verified at build time.
COPY scripts/fetch_diarization_models.py /tmp/
RUN python /tmp/fetch_diarization_models.py /opt/models/diarization
# Nemotron 3 Diarization's licence (OpenMDW 1.1) and notices, next to the model.
COPY models/nemotron/ /opt/models/diarization/nemotron/
COPY requirements-worker.txt .
RUN pip install -r requirements-worker.txt

FROM system AS app
COPY . .
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]

FROM worker-deps AS worker
COPY . .
CMD ["python", "-m", "app.worker_entry"]

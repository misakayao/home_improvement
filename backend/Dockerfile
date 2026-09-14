FROM ghcr.io/astral-sh/uv:python3.12-trixie-slim@sha256:5c3dfb9213dc91565ee6a14ad42ebaf2821d25f1d18ebcbaf70c65a2dbc4a8c7
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*
COPY requirements.txt ./
RUN uv pip install --system --no-cache -r requirements.txt
RUN mkdir -p /opt/voices && python -m piper.download_voices --data-dir /opt/voices zh_CN-huayan-medium
RUN uv pip install --system --no-cache faster-whisper==1.2.1
RUN python -c "from faster_whisper import WhisperModel; WhisperModel('base', device='cpu', compute_type='int8', download_root='/opt/asr')"
COPY app ./app
COPY skills ./skills
COPY migrations ./migrations
COPY tests ./tests
COPY alembic.ini ./
CMD ["sh", "-c", "alembic upgrade head && python -m app.bootstrap && uvicorn app.main:app --host 0.0.0.0 --port 8000 --no-access-log"]

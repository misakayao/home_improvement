FROM ghcr.io/astral-sh/uv:python3.12-trixie-slim@sha256:5c3dfb9213dc91565ee6a14ad42ebaf2821d25f1d18ebcbaf70c65a2dbc4a8c7
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt ./
RUN uv pip install --system --no-cache -r requirements.txt
COPY app ./app
COPY skills ./skills
COPY migrations ./migrations
COPY tests ./tests
COPY alembic.ini ./
CMD ["sh", "-c", "alembic upgrade head && python -m app.bootstrap && uvicorn app.main:app --host 0.0.0.0 --port 8000 --no-access-log"]

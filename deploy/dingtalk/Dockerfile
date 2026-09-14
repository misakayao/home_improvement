FROM ghcr.io/astral-sh/uv:python3.12-trixie-slim@sha256:5c3dfb9213dc91565ee6a14ad42ebaf2821d25f1d18ebcbaf70c65a2dbc4a8c7
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY requirements.lock.txt .
RUN uv pip install --system --no-cache -r requirements.lock.txt
COPY core.py gateway.py business.py test_core.py test_business.py test_audio.py ./
CMD ["python", "gateway.py"]


FROM family-os-core-api:pre-push-v1
WORKDIR /probe
COPY app.py index.html test_probe.py ./
CMD ["uvicorn","app:app","--host","0.0.0.0","--port","8000","--no-access-log"]

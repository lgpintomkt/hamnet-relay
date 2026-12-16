FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
RUN pip install --no-cache-dir aiohttp==3.14.5 && mkdir -p /run/relay/owned && chown 10001:10001 /run/relay/owned
COPY station.py android.py test_station.py test_wire.py ./
COPY web ./web
USER 10001:10001
CMD ["python","station.py"]

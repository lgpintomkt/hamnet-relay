FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
RUN pip install --no-cache-dir aiohttp==3.14.5 "cryptography>=44" && mkdir -p /run/relay/owned /var/lib/relay/owned && chown 10001:10001 /run/relay/owned /var/lib/relay/owned
COPY headless.py profiles.py access.py station.py android.py test_station.py test_wire.py ./
COPY enrollment ./enrollment
RUN mkdir /app/vault && touch /app/vault/.initialized && chown 10001:10001 /app/vault && chmod 700 /app/vault
COPY web ./web
USER 10001:10001
CMD ["python","station.py"]

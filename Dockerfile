FROM python:3.12-slim AS relay
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
RUN pip install --no-cache-dir aiohttp==3.14.5 "cryptography>=44" && mkdir -p /run/relay/owned /var/lib/relay/owned && chown 10001:10001 /run/relay/owned /var/lib/relay/owned
COPY headless.py access.py station.py ./
COPY enrollment ./enrollment
COPY voip ./voip
RUN mkdir /app/vault && touch /app/vault/.initialized && chown 10001:10001 /app/vault && chmod 700 /app/vault
COPY web ./web
USER 10001:10001
CMD ["python","station.py"]

FROM python:3.12-slim AS prompts
WORKDIR /build
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*
COPY voip/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY voip ./voip
ARG LANGUAGE=en
RUN python -m voip.assets "$LANGUAGE" && python -m voip.render --lang "$LANGUAGE"

FROM relay AS phone
USER root
RUN mkdir -p /run/phone/owned && chown 10001:10001 /run/phone/owned
COPY --from=prompts /build/prompts /app/prompts
USER 10001:10001

FROM phone AS phone_test
USER root
RUN apt-get update && apt-get install -y --no-install-recommends libstdc++6 && rm -rf /var/lib/apt/lists/* && pip install --no-cache-dir --only-binary=:all: pjsua2-python==2.15.1.post1
USER 10001:10001
CMD ["python", "-m", "voip.check_sip", "--ivr"]

FROM relay AS default

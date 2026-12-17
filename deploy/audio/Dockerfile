FROM python:3.12-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends chromium \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --no-log-init -u 10002 -M -d /tmp audio-worker
ENV HOME=/tmp PYTHONUNBUFFERED=1
COPY run_audio.py /
USER 10002:10002
CMD ["python3", "/run_audio.py"]

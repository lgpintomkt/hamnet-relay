FROM golang:1.25-bookworm AS build
RUN CGO_ENABLED=0 go install github.com/la5nta/pat@v0.17.0

FROM python:3.12-slim
RUN mkdir -p /var/lib/relay-mail && chown 10001:10001 /var/lib/relay-mail
COPY --from=build /go/bin/pat /usr/local/bin/pat
COPY alerts.py pat_send.py test_pat.py /
USER 10001:10001
RUN HOME=/tmp pat version && python3 /test_pat.py
CMD ["python3", "-u", "/alerts.py", "run"]

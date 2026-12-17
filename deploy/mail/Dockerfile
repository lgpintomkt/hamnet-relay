FROM golang:1.25-bookworm AS build
RUN CGO_ENABLED=0 go install github.com/la5nta/pat@v0.17.0

# Reuse Pat's exact dependency versions and checksums from the cached module.
WORKDIR /build
COPY outbox.go .
RUN cp /go/pkg/mod/github.com/la5nta/pat@v0.17.0/go.mod /go/pkg/mod/github.com/la5nta/pat@v0.17.0/go.sum . && \
    CGO_ENABLED=0 go build -mod=readonly -o /go/bin/relay-outbox outbox.go

FROM python:3.12-slim
RUN groupadd -g 10001 relay && useradd --no-log-init -u 10001 -g relay -M -d /tmp relay && \
    mkdir -p /var/lib/relay-mail && chown 10001:10001 /var/lib/relay-mail
COPY --from=build /go/bin/pat /usr/local/bin/pat
COPY --from=build /go/bin/relay-outbox /usr/local/bin/relay-outbox
COPY alerts.py pat_send.py test_pat.py /
USER 10001:10001
RUN HOME=/tmp pat version && RELAY_IMAGE_TEST=1 python3 /test_pat.py
CMD ["python3", "-u", "/alerts.py", "run"]

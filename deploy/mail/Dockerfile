FROM golang:1.25-bookworm AS build
WORKDIR /src
COPY go.mod *.go ./
RUN go mod tidy && go test -timeout 30s ./... && CGO_ENABLED=0 go build -o /b2send .

FROM python:3.12-slim
RUN mkdir -p /var/lib/relay-mail && chown 10001:10001 /var/lib/relay-mail
COPY --from=build /b2send /usr/local/bin/b2send
COPY alerts.py /alerts.py
USER 10001:10001
CMD ["python3", "-u", "/alerts.py", "run"]

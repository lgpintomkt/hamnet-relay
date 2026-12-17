FROM debian:bookworm-slim
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      ca-certificates postfix python3 && rm -rf /var/lib/apt/lists/* \
    && mkdir -p /var/lib/relay-mail \
    && postconf -MX smtp/inet \
    && postconf -F smtp/unix/chroot=n relay/unix/chroot=n tlsmgr/unix/chroot=n \
    && postconf -e 'inet_interfaces = loopback-only' 'inet_protocols = ipv4' \
        'mydestination =' 'relayhost =' 'local_transport = error:local delivery disabled' \
        'smtp_tls_security_level = may' 'smtp_tls_CAfile = /etc/ssl/certs/ca-certificates.crt' \
        'maillog_file = /dev/stdout' 'maximal_queue_lifetime = 4h' 'bounce_queue_lifetime = 1h' \
    && postconf -M 'postlog/unix-dgram=postlog unix-dgram n - n - 1 postlogd'
COPY alerts.py /alerts.py
CMD ["python3", "-u", "/alerts.py", "run"]

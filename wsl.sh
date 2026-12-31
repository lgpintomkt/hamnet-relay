#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
export COMPOSE_FILE=compose.yaml:deploy/mail.yaml
export HEADLESS_URL="${HEADLESS_URL:-http://127.0.0.1:8787}"
if [[ $HEADLESS_URL == http://127.0.0.1:8787 ]]; then
    export COMPOSE_FILE="$COMPOSE_FILE:compose.headless.yaml"
fi
if [[ -n ${SUDO_USER:-} ]]; then operator_home=$(getent passwd "$SUDO_USER" | cut -d: -f6); fi
export HEADLESS_TOKEN_FILE="${HEADLESS_TOKEN_FILE:-${operator_home:-$HOME}/.config/qso-one-headless/token}"
if [[ ${1:-} == hamnet ]]; then
    ip=${2:?Supply the dedicated HAMNET IPv4 address}
    python3 -c 'import ipaddress as ip, sys
if ip.ip_address(sys.argv[1]) not in ip.ip_network("44.128.0.0/10"):
    sys.exit("Expected a HAMNET address in 44.128.0.0/10")' "$ip"
    export HAMNET_HOST="${3:-}"
    if [[ -n $HAMNET_HOST && ! $HAMNET_HOST =~ ^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.wg\.hamnet\.cloud$ ]]; then
        echo "Supply only the assigned hostname, e.g. cr7cke-2.wg.hamnet.cloud" >&2
        exit 1
    fi
    if [[ ! -f station.toml ]]; then
        echo "Copy station.toml.example to station.toml and check the operator contact details." >&2
        exit 1
    fi
    mail_mode=$(python3 deploy/mail/alerts.py check)
    if [[ $mail_mode == on ]]; then
        install -d -m 0755 /run/relay-winlink
        install -d -m 0750 -g 10001 /etc/hamnet-relay/winlink
        export RELAY_WINLINK=1 COMPOSE_PROFILES=notifications
    fi
    export HAMNET_ORIGIN="http://$ip"
    export COMPOSE_FILE="$COMPOSE_FILE:deploy/hamnet.yaml"
    set -- start
fi
case "${1:-}" in
  start)
    export RELAY_WSL_STACK=1
    exec bash start.sh
    ;;
  mail-test)
    exec docker compose --profile notifications exec -T alerts python3 /alerts.py test
    ;;
  mail-login|mail-tactical-login)
    file_name=password
    label=Winlink
    if [[ $1 == mail-tactical-login ]]; then
        tactical=${2:-}
        tactical=${tactical^^}
        if [[ ! $tactical =~ ^[A-Z]{3,}(-[A-Z0-9]+)?$ || ${#tactical} -gt 24 ]]; then
            echo "Supply the registered tactical name, e.g. mail-tactical-login WEBDV-CR7CKE" >&2
            exit 2
        fi
        file_name="tactical-$tactical"
        label="$tactical"
    fi
    install -d -m 0750 -g 10001 /etc/hamnet-relay/winlink
    IFS= read -r -s -p "$label secure login password (empty to remove): " secret
    echo
    path="/etc/hamnet-relay/winlink/$file_name"
    if [[ -z $secret ]]; then
        rm -f "$path"
        echo "$label password removed."
    else
        file=$(mktemp /etc/hamnet-relay/winlink/.secret.XXXXXX)
        printf '%s' "$secret" > "$file"
        chgrp 10001 "$file"
        chmod 0640 "$file"
        mv "$file" "$path"
        echo "$label password saved. CMS has not verified it yet."
    fi
    unset secret
    ;;
  mail-logs)
    exec docker compose --profile notifications logs --tail=80 alerts
    ;;
  pending|users|approve|reject|extend|revoke)
    exec docker compose exec -T backend python station.py "$@"
    ;;
  stop)
    docker compose --profile notifications down
    ;;
  *) echo "Use sudo bash wsl.sh start, hamnet IP [hostname], mail-test, mail-login, mail-logs, pending, users, approve CODE [duration], reject CODE, extend CALL duration, revoke CALL or stop" >&2; exit 2 ;;
esac

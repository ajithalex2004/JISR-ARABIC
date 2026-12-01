#!/bin/sh
# Self-hosting only (docker-compose.prod.yml sets SELFHOST_TLS=1); does nothing on Railway.
# Run by the nginx image before nginx starts:
#   1. writes the HTTPS server blocks for APP_DOMAIN and API_DOMAIN;
#   2. if there is no certificate yet, makes a temporary self-signed one so nginx can start
#      (replace it with scripts/selfhost/init-certs.sh or scripts/selfhost/install-own-cert.sh);
#   3. reloads nginx every 6 hours so renewed certificates are picked up.
set -e
[ "${SELFHOST_TLS:-0}" = "1" ] || exit 0
: "${APP_DOMAIN:?APP_DOMAIN is not set}"
: "${API_DOMAIN:?API_DOMAIN is not set}"

envsubst '${APP_DOMAIN} ${API_DOMAIN}' < /etc/nginx/selfhost/jisr.conf.template > /etc/nginx/conf.d/jisr.conf
rm -f /etc/nginx/conf.d/default.conf

live=/etc/letsencrypt/live/jisr
if [ ! -s "$live/fullchain.pem" ] || [ ! -s "$live/privkey.pem" ]; then
    mkdir -p "$live"
    openssl req -x509 -nodes -newkey rsa:2048 -days 7 -subj "/CN=$APP_DOMAIN" \
        -keyout "$live/privkey.pem" -out "$live/fullchain.pem" >/dev/null 2>&1
    touch "$live/.temporary"
    echo "JISR: no HTTPS certificate yet, using a temporary self-signed one. Run scripts/selfhost/init-certs.sh."
fi

( while :; do sleep 21600; nginx -s reload >/dev/null 2>&1 || true; done ) &

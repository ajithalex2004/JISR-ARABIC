#!/usr/bin/env bash
# Get the free Let's Encrypt HTTPS certificate for APP_DOMAIN and API_DOMAIN.
# Run once, after both DNS names point at this server and the stack is running.
# Renewal is automatic (the certbot service). Add STAGING=1 to test without using up rate limits.
#   ./scripts/selfhost/init-certs.sh
. "$(dirname "$0")/common.sh"
: "${APP_DOMAIN:?Set APP_DOMAIN in .env}"
: "${API_DOMAIN:?Set API_DOMAIN in .env}"
: "${LETSENCRYPT_EMAIL:?Set LETSENCRYPT_EMAIL in .env}"

"${DC[@]}" up -d web

# Remove the temporary self-signed certificate nginx started with (never a real one).
"${DC[@]}" run --rm --no-deps --entrypoint sh certbot -c \
    'if [ -f /etc/letsencrypt/live/jisr/.temporary ]; then rm -rf /etc/letsencrypt/live/jisr /etc/letsencrypt/archive/jisr /etc/letsencrypt/renewal/jisr.conf; fi'

staging=()
[ "${STAGING:-0}" = "1" ] && staging=(--staging)
"${DC[@]}" run --rm --no-deps --entrypoint certbot certbot certonly --webroot -w /var/www/certbot \
    --cert-name jisr -d "$APP_DOMAIN" -d "$API_DOMAIN" \
    --email "$LETSENCRYPT_EMAIL" --agree-tos --no-eff-email --non-interactive "${staging[@]}"

"${DC[@]}" exec web nginx -s reload
echo "HTTPS certificate installed for $APP_DOMAIN and $API_DOMAIN. It renews automatically."

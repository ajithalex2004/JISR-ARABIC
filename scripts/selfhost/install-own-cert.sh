#!/usr/bin/env bash
# Use your own certificate (e.g. from Etisalat or another certificate authority) instead of
# Let's Encrypt. The certificate must cover both APP_DOMAIN and API_DOMAIN.
#   ./scripts/selfhost/install-own-cert.sh /path/to/fullchain.pem /path/to/privkey.pem
# fullchain.pem = your certificate followed by the intermediate certificate(s).
# Renew it yourself before it expires, by running this script again with the new files.
. "$(dirname "$0")/common.sh"
fullchain="${1:?Usage: install-own-cert.sh fullchain.pem privkey.pem}"
privkey="${2:?Usage: install-own-cert.sh fullchain.pem privkey.pem}"
[ -s "$fullchain" ] && [ -s "$privkey" ] || { echo "Certificate or key file is missing or empty." >&2; exit 1; }

"${DC[@]}" up -d web
# Replace whatever is there (temporary or Let's Encrypt) with plain files; certbot then leaves it alone.
"${DC[@]}" exec web sh -c 'rm -rf /etc/letsencrypt/live/jisr /etc/letsencrypt/archive/jisr /etc/letsencrypt/renewal/jisr.conf && mkdir -p /etc/letsencrypt/live/jisr'
"${DC[@]}" cp "$fullchain" web:/etc/letsencrypt/live/jisr/fullchain.pem
"${DC[@]}" cp "$privkey" web:/etc/letsencrypt/live/jisr/privkey.pem
"${DC[@]}" exec web sh -c 'chmod 755 /etc/letsencrypt/live/jisr && chmod 644 /etc/letsencrypt/live/jisr/fullchain.pem && chmod 600 /etc/letsencrypt/live/jisr/privkey.pem && nginx -t && nginx -s reload'
sleep 3  # let nginx finish switching to the new certificate
echo "Your certificate is installed."

#!/usr/bin/env bash
# Update the server to the latest main branch and restart what changed.
# Run by .github/workflows/deploy-selfhost.yml after each merge (once enabled), or by hand:
#   ./scripts/selfhost/deploy.sh
. "$(dirname "$0")/common.sh"

echo "$(date -Is) fetching the latest code"
git fetch --quiet origin main
git merge --ff-only origin/main

echo "$(date -Is) building and restarting"
"${DC[@]}" build --pull
"${DC[@]}" up -d --remove-orphans

echo "$(date -Is) waiting for the API to report healthy"
for _ in $(seq 1 60); do
    if "${DC[@]}" exec -T api curl -fsS http://localhost:8000/api/health >/dev/null 2>&1; then
        docker image prune -f >/dev/null
        echo "$(date -Is) deployed $(git rev-parse --short HEAD)"
        exit 0
    fi
    sleep 5
done
echo "The API did not become healthy within 5 minutes. Logs: docker compose -f docker-compose.prod.yml logs --tail 200 api" >&2
exit 1

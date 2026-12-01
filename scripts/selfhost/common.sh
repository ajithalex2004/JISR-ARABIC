# Shared by the scripts in scripts/selfhost/: go to the project folder, read .env, define $DC.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"
if [ ! -f .env ]; then
    echo "No .env in $ROOT: copy .env.selfhost.example to .env and fill it in." >&2
    exit 1
fi
# Read KEY=VALUE lines the way docker compose does (values may contain spaces; quotes optional).
while IFS= read -r line || [ -n "$line" ]; do
    line="${line%$'\r'}"
    case "$line" in ''|'#'*) continue ;; esac
    key="${line%%=*}"
    value="${line#*=}"
    [[ "$key" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] || continue
    if [[ "$value" == \"*\" || "$value" == \'*\' ]]; then value="${value:1:${#value}-2}"; fi
    export "$key=$value"
done < .env
DC=(docker compose -f "$ROOT/docker-compose.prod.yml")
POSTGRES_USER="${POSTGRES_USER:-jisr_user}"
POSTGRES_DB="${POSTGRES_DB:-jisr_production}"

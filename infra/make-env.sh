#!/usr/bin/env bash
# Writes infra/.env with fresh throwaway secrets for a lab run.
set -euo pipefail
cd "$(dirname "$0")"
[ -f .env ] && { echo ".env exists"; exit 0; }
cat > .env <<EOT
VERSION=1.12.6
INFRAHUB_ANALYTICS_ENABLE=false
INFRAHUB_INITIAL_ADMIN_TOKEN=$(cat /proc/sys/kernel/random/uuid)
INFRAHUB_SECURITY_SECRET_KEY=$(cat /proc/sys/kernel/random/uuid)
PDNS_API_KEY=$(head -c 24 /dev/urandom | base64 | tr -dc a-zA-Z0-9)
EOT
chmod 600 .env
echo "wrote infra/.env"

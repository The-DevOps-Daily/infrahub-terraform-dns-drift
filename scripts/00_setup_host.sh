#!/usr/bin/env bash
# Prepare a fresh Ubuntu 24.04 host: Docker, OpenTofu (signed apt repo), Python venv,
# then start Infrahub 1.12.6 + PowerDNS + the local Git server.
# Writes results/setup-timings.txt.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=$PWD
mkdir -p results
T=$ROOT/results/setup-timings.txt
stamp() { echo "$(date -u +%FT%T.%3NZ) $*" | tee -a "$T"; }

stamp "start"
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -y -q docker.io docker-compose-v2 python3-venv dnsutils jq git curl gnupg >/dev/null
stamp "apt packages installed"

# OpenTofu from its signed apt repository (keys from get.opentofu.org / packages.opentofu.org).
install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://get.opentofu.org/opentofu.gpg -o /etc/apt/keyrings/opentofu.gpg
curl -fsSL https://packages.opentofu.org/opentofu/tofu/gpgkey | gpg --no-tty --batch --dearmor -o /etc/apt/keyrings/opentofu-repo.gpg
chmod a+r /etc/apt/keyrings/opentofu.gpg /etc/apt/keyrings/opentofu-repo.gpg
echo "deb [signed-by=/etc/apt/keyrings/opentofu.gpg,/etc/apt/keyrings/opentofu-repo.gpg] https://packages.opentofu.org/opentofu/tofu/any/ any main" > /etc/apt/sources.list.d/opentofu.list
apt-get update -q && apt-get install -y -q tofu >/dev/null
stamp "tofu $(tofu version | head -1)"

python3 -m venv .venv
.venv/bin/pip install -q "infrahub-sdk[ctl]==1.25.0" "dnspython==2.8.0"
stamp "python venv ready"

cd infra
curl -fsSL https://infrahub.opsmill.io/1.12.6 -o docker-compose.yml
./make-env.sh
# Bare repo served by the gitd container; post-update keeps dumb HTTP info fresh.
mkdir -p git && git init -q --bare -b main git/infra.git
mv git/infra.git/hooks/post-update.sample git/infra.git/hooks/post-update
docker compose -p infrahub pull -q
stamp "images pulled"
docker compose -p infrahub up -d
until curl -fs http://127.0.0.1:8000/api/config >/dev/null; do sleep 2; done
stamp "infrahub api answering"
docker compose -p infrahub ps --format '{{.Service}} {{.Status}}' | tee -a "$T"
docker images --format '{{.Repository}}:{{.Tag}} {{.Size}}' | tee -a "$T"

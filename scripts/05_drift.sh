#!/usr/bin/env bash
# Drift experiment: time the detectors on a clean estate, break it four ways outside Infrahub,
# record what `tofu plan` and drift_check.py each report, then repair.
# Output: results/drift/*.txt and results/drift/timings.tsv
set -uo pipefail
cd "$(dirname "$0")/.."
PY=.venv/bin/python
OUT=results/drift
mkdir -p "$OUT"
set -a; . infra/.env; set +a
plan() { tofu -chdir=tofu plan -detailed-exitcode -input=false -no-color -lock=false; }
t() { local s e; s=$(date +%s.%N); "$@" > /dev/null 2>&1; local rc=$?; e=$(date +%s.%N); awk -v a="$s" -v b="$e" -v rc="$rc" 'BEGIN{printf "%s %.3f\n", rc, b-a}'; }

echo -e "detector\tsample\texit\tseconds" > "$OUT/timings.tsv"
for i in 1 2 3 4 5; do
  read -r rc s < <(t plan); echo -e "tofu_plan_clean\t$i\t$rc\t$s" >> "$OUT/timings.tsv"
  read -r rc s < <(t $PY scripts/drift_check.py); echo -e "drift_check_clean\t$i\t$rc\t$s" >> "$OUT/timings.tsv"
done

$PY scripts/break_dns.py change add delete hand-edit | tee "$OUT/01-break.txt"

plan > "$OUT/02-tofu-plan.txt" 2>&1; echo "exit=$?" >> "$OUT/02-tofu-plan.txt"
$PY scripts/drift_check.py > "$OUT/03-drift-check.txt" 2>&1; echo "exit=$?" >> "$OUT/03-drift-check.txt"
for i in 1 2 3 4 5; do
  read -r rc s < <(t plan); echo -e "tofu_plan_drifted\t$i\t$rc\t$s" >> "$OUT/timings.tsv"
  read -r rc s < <(t $PY scripts/drift_check.py); echo -e "drift_check_drifted\t$i\t$rc\t$s" >> "$OUT/timings.tsv"
done

# Repair 1: redeploy from Infrahub (re-fetch artifacts over the hand edit, then apply).
$PY - > "$OUT/04-redeploy.txt" 2>&1 <<'EOF'
import asyncio, sys
sys.path.insert(0, "scripts")
import lab
print(asyncio.run(lab.deploy(lab.client())))
EOF
$PY scripts/drift_check.py > "$OUT/05-drift-check-after-redeploy.txt" 2>&1; echo "exit=$?" >> "$OUT/05-drift-check-after-redeploy.txt"

# Repair 2: the hand-added record is not in Infrahub and not in tofu state; remove it explicitly.
$PY - <<'EOF'
import sys
sys.path.insert(0, "scripts")
import lab
lab.pdns_patch("fra.lab.test", [{"name": "debug-tmp.fra.lab.test.", "type": "A", "changetype": "DELETE"}])
EOF
$PY scripts/drift_check.py > "$OUT/06-drift-check-clean.txt" 2>&1; echo "exit=$?" >> "$OUT/06-drift-check-clean.txt"
plan > "$OUT/07-tofu-plan-clean.txt" 2>&1; echo "exit=$?" >> "$OUT/07-tofu-plan-clean.txt"
tail -n 3 "$OUT"/0*.txt

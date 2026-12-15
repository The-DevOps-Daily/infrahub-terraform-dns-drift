# infrahub-terraform-dns-drift

Infrahub as the source of truth for a small estate (3 sites, 120 servers, 120 IP addresses,
3 DNS zones, 132 records). A Python transform renders each zone as OpenTofu JSON, Infrahub keeps
it as an artifact, OpenTofu applies it to a local PowerDNS. Then the benchmark times a change of
1, 10 and 100 records from an Infrahub branch to answers in DNS, and the drift scripts break
PowerDNS by hand and show which tool sees what.

Everything runs on one throwaway Ubuntu 24.04 host (we used 8 vCPU / 16 GB, the size Infrahub
recommends). No cloud DNS, no real domains: zones are under `.test`.

```bash
sudo bash scripts/00_setup_host.sh      # Docker, OpenTofu, venv, Infrahub 1.12.6 + PowerDNS + git server
.venv/bin/python scripts/01_load.py     # schema + estate into Infrahub main
.venv/bin/python scripts/02_add_repo.py # register the repo, wait for 3 zone artifacts, first tofu apply
.venv/bin/python scripts/04_bench.py --sizes 1,10,100 --repeats 7 --warmup 1
.venv/bin/python scripts/summarize.py
bash scripts/05_drift.sh                # break PowerDNS 4 ways, record tofu plan vs drift_check.py
python3 tests/test_zone_terraform.py    # offline: escaping and validation in the transform
```

Infrahub's UI and API listen on port 8000. Keep the host behind a firewall and use an SSH tunnel
(`ssh -L 8000:127.0.0.1:8000 host`); the default login is `admin` / `infrahub`.

## What each file does

| File | Role |
|---|---|
| `schemas/lab.yml` | Sites, servers, IP addresses, services, DNS zones and records. An A record points at an IP address object, so re-addressing a server changes its record. |
| `.infrahub.yml` | Registers the query, the Python transform and the `zone_terraform` artifact definition (target group `dns_zones`). |
| `queries/zone_records.gql` | The data the transform gets for one zone. |
| `transforms/zone_terraform.py` | Renders one zone as `powerdns_zone` + `powerdns_record` resources in OpenTofu JSON. Every string from Infrahub is escaped (`${` to `$${`, `%{` to `%%{`) so OpenTofu cannot evaluate it, record names and CNAME targets must be valid DNS names, and TXT values with control characters are rejected (the artifact fails, so the proposed change shows it). |
| `tests/test_zone_terraform.py` | Shows a TXT value with `${file(...)}` rendered literally, and bad names rejected. Runs without Infrahub. |
| `infra/docker-compose.override.yml` | Adds PowerDNS 5.0.11 and a plain HTTP git server to the official Infrahub compose file. |
| `scripts/01_load.py` | Loads the schema and the estate. |
| `scripts/02_add_repo.py` | Pushes the repo to the local git server, adds it as a read-only repository, waits for artifacts, runs the first apply. |
| `scripts/04_bench.py` | One run = branch, re-IP N servers, proposed change, wait for the pipeline, merge, wait for the regenerated artifacts on main, fetch + `tofu apply`, resolve every changed name. Writes `results/runs.jsonl`, stamped with a hash of the code. |
| `scripts/summarize.py` | Medians and ranges per N. Refuses a file with mixed stamps. |
| `scripts/break_dns.py` | Drift outside Infrahub: change, add and delete records in PowerDNS, hand-edit a generated file. |
| `scripts/drift_check.py` | Compares the artifacts on main with PowerDNS and with the local `*.tf.json` files. |
| `scripts/05_drift.sh` | The drift experiment, with timings for both detectors. |

## Results

Infrahub 1.12.6 Community, OpenTofu 1.13.11, PowerDNS 5.0.11, one 8 vCPU / 16 GB host.
1 warm-up run, then 7 runs each of N = 1, 10, 100 in rotation. All 21 succeeded; every check passed.
Median (min-max) seconds, from `results/summary.md`:

| N | branch + edits + PC | checks | merge | artifacts on main | fetch + apply | total to applied |
|---|---|---|---|---|---|---|
| 1 | 3.3 (2.0-8.0) | 23.2 (15.9-32.8) | 6.7 (5.6-8.2) | 7.1 (5.2-8.2) | 2.5 (1.9-4.4) | 41.7 (31.0-58.2) |
| 10 | 3.5 (2.3-5.4) | 22.6 (19.4-24.1) | 6.8 (4.6-9.5) | 8.4 (5.6-10.6) | 2.6 (2.2-4.4) | 44.2 (38.2-48.4) |
| 100 | 6.8 (5.7-11.7) | 22.8 (20.3-29.4) | 8.2 (6.8-9.6) | 7.7 (5.4-10.8) | 3.5 (3.3-5.4) | 50.1 (44.8-60.3) |

Drift (`results/drift/`): `tofu plan` caught a changed and a deleted record, missed a record added
in PowerDNS by hand, and planned to push a hand edit of a generated file. `drift_check.py` caught all four.

Files in `results/`:

- `runs.jsonl`, `summary.md`, `summary.json`, `bench.log`: the measured runs.
- `trial.jsonl`, `trial-early-merge-tasks.json`, `trial-early-merge-failures.json`: the first trial,
  whose check detector merged after the first validator. The artifact check then failed with
  `MERGE_IN_PROGRESS` / `BRANCH_ALREADY_MERGED`. Kept as evidence; not in the summary.
- `trial2.jsonl`: the trial after the fix.
- `drift/`: the drift experiment outputs and detector timings; `drift-check-*.json`: each check run.
- `setup-timings.txt`, `docker-stats-idle.tsv`, `free-idle.txt`, `initial-deploy.json`, `proposed-changes.json`.
- `demo_pc.py`, `expand.mjs`: the open proposed change and the screenshots used in the post.

Note: the measured runs used the transform from commit `a0cce22`, before the escaping and validation
were added (code stamp `a22ad9a0b9f1d299` in `runs.jsonl`). For the demo estate both versions render
identical output (checked for all 3 zones, with base and re-addressed IPs), so the numbers still apply.

Note: the Playwright image for the screenshots was pulled on the host during the benchmark (done at 21:46:20 UTC),
during runs 7 and 8. Their totals (41.5 s and 44.4 s) are within the range of the other runs.

Write-up: https://devops-daily.com/posts/infrahub-terraform-dns-drift

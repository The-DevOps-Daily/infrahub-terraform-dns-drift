"""Compare what Infrahub generated (the zone artifacts on main) with what PowerDNS serves,
and the local *.tf.json files with the artifact checksums.

Finds three things `tofu plan` cannot see on its own: records added by hand in PowerDNS,
hand edits to the generated files, and generated files that are older than the artifact.
Exit code 1 when anything differs. Writes results/drift-check-<time>.json."""

import asyncio
import hashlib
import json
import sys
import time
from datetime import datetime, timezone

import lab


def norm(rtype: str, values: list) -> list:
    return sorted(v.rstrip(".") if rtype in ("CNAME", "NS") else v for v in values)


async def main():
    t0 = time.monotonic()
    c = lab.client()
    arts = await lab.artifacts(c)
    report = {"changed": [], "missing": [], "extra": [], "files": []}
    for zone, a in sorted(arts.items()):
        raw = await lab.fetch_storage(a["storage_id"])
        desired = {}
        for r in json.loads(raw)["resource"]["powerdns_record"].values():
            desired[(r["name"], r["type"])] = (r["ttl"], norm(r["type"], r["records"]))
        live = {}
        for rr in lab.pdns_zone(zone):
            if rr["type"] in ("SOA", "NS") and rr["name"] == f"{zone}.":
                continue  # the zone apex is managed by PowerDNS itself
            live[(rr["name"], rr["type"])] = (rr["ttl"], norm(rr["type"], [x["content"] for x in rr["records"]]))
        for key, want in desired.items():
            if key not in live:
                report["missing"].append({"name": key[0], "type": key[1], "want": want[1]})
            elif live[key] != want:
                report["changed"].append({"name": key[0], "type": key[1], "want": want, "live": live[key]})
        for key, have in live.items():
            if key not in desired:
                report["extra"].append({"name": key[0], "type": key[1], "live": have[1]})

        f = lab.tf_file(zone)
        local = hashlib.md5(f.read_bytes()).hexdigest() if f.exists() else None
        if local != a["checksum"]:
            report["files"].append({"file": f.name, "local_md5": local, "artifact_md5": a["checksum"]})
    report["seconds"] = round(time.monotonic() - t0, 3)

    for kind in ("changed", "missing", "extra", "files"):
        for item in report[kind]:
            print(f"{kind.upper():8} {json.dumps(item)}")
    total = sum(len(report[k]) for k in ("changed", "missing", "extra", "files"))
    print(f"{total} difference(s) across {len(arts)} zones in {report['seconds']}s")
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lab.write_json(lab.RESULTS / f"drift-check-{ts}.json", report)
    sys.exit(1 if total else 0)


asyncio.run(main())

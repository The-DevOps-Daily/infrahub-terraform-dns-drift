"""Summarize results/runs.jsonl per N. Refuses files with mixed or missing stamps.
Medians are taken per stage and for the per-run total; totals are never sums of medians."""

import json
import statistics
import sys
from collections import defaultdict

import lab

STAGES = ["propose_s", "checks_s", "merge_s", "regen_s", "deploy_s", "apply_s", "total_to_applied_s", "dns_visible_s"]


def main(path=str(lab.RESULTS / "runs.jsonl")):
    rows = [json.loads(l) for l in open(path) if l.strip()]
    stamps = {json.dumps(r.get("stamp"), sort_keys=True) for r in rows}
    if len(stamps) != 1 or None in [r.get("stamp") for r in rows]:
        sys.exit(f"refusing: {len(stamps)} different stamps in {path}")
    by_n = defaultdict(list)
    failed = defaultdict(list)
    warm = 0
    for r in rows:
        if r["warmup"]:
            warm += 1
            continue
        (by_n if r["ok"] else failed)[r["n"]].append(r)
    out = {"stamp": rows[0]["stamp"], "warmup_runs": warm, "sizes": {}}
    lines = [f"stamp: {rows[0]['stamp']}  (warm-up runs dropped: {warm})", ""]
    lines.append("| N | ok | failed | " + " | ".join(s.replace("_s", "") for s in STAGES) + " |")
    lines.append("|---" * (3 + len(STAGES)) + "|")
    for n in sorted(set(by_n) | set(failed)):
        runs = by_n[n]
        stats = {}
        for s in STAGES:
            v = [r[s] for r in runs]
            stats[s] = {"median": statistics.median(v), "min": min(v), "max": max(v), "samples": v} if v else None
        out["sizes"][n] = {"ok": len(runs), "failed": len(failed[n]),
                           "errors": [r["error"] for r in failed[n]], "stats": stats}
        cells = [f"{stats[s]['median']:.1f} ({stats[s]['min']:.1f}-{stats[s]['max']:.1f})" if stats[s] else "-" for s in STAGES]
        lines.append(f"| {n} | {len(runs)} | {len(failed[n])} | " + " | ".join(cells) + " |")
    lines += ["", "cells: median (min-max) seconds"]
    val = defaultdict(int)
    for r in rows:
        for v in r.get("validators", []):
            val[(v["label"], v["conclusion"])] += 1
    lines += ["", "validators seen (label, conclusion, count):"] + [f"  {k[0]} | {k[1]} | {c}" for k, c in sorted(val.items())]
    print("\n".join(lines))
    lab.write_json(lab.RESULTS / "summary.json", out)
    (lab.RESULTS / "summary.md").write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    main(*sys.argv[1:])

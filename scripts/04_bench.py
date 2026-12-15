"""Time a change of N DNS records from an Infrahub branch to records served by PowerDNS.

Each run re-addresses N servers (flips their IP between two subnets) on a new branch,
opens a proposed change, waits for its checks, merges it, waits until the zone artifacts
on main contain the new addresses, applies them with OpenTofu and resolves every changed
name. One JSON line per run goes to results/runs.jsonl, stamped with the code hash."""

import argparse
import asyncio
import fcntl
import ipaddress
import json
import random
import sys
import threading
import time
from datetime import datetime, timezone

import dns.resolver

import lab

PC_QUERY = """
query ($id: ID!) {
  CoreProposedChange(ids: [$id]) {
    edges { node {
      state { value }
      validations { edges { node {
        display_label
        state { value }
        conclusion { value }
        started_at { value }
        completed_at { value }
      } } }
    } }
  }
}"""

SERVERS_QUERY = """
query { LabServer { edges { node { name { value } primary_ip { node { id address { value } } } } } } }"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


async def merge_mutation(c) -> str:
    data = await c.execute_graphql(query="{ __schema { mutationType { fields { name } } } }")
    names = {f["name"] for f in data["__schema"]["mutationType"]["fields"]}
    return "CoreProposedChangeMerge" if "CoreProposedChangeMerge" in names else "update-state"


async def merge(c, pc_id: str, how: str) -> None:
    if how == "CoreProposedChangeMerge":
        q = "mutation ($id: String!) { CoreProposedChangeMerge(data: {id: $id}) { ok } }"
        await c.execute_graphql(query=q, variables={"id": pc_id})
    else:
        q = 'mutation ($id: String!) { CoreProposedChangeUpdate(data: {id: $id, state: {value: "merged"}}) { ok } }'
        await c.execute_graphql(query=q, variables={"id": pc_id})


TASKS_QUERY = 'query ($b: String!) { InfrahubTask(branch: $b, limit: 200) { edges { node { workflow state } } } }'
TERMINAL = {"COMPLETED", "FAILED", "CANCELLED", "CRASHED"}


async def wait_checks(c, pc_id: str, branch: str, expected: int, timeout: float = 900):
    """The pipeline is done when `expected` validators exist and are completed AND every task
    Infrahub ran on the branch is in a terminal state. Returns the time that first held, after
    it held for 5 s more (the confirmation wait is not counted). Validators appear one at a time
    with gaps over 3 s, so watching validators alone merges too early."""
    start = time.monotonic()
    first_done, seen = None, None
    while time.monotonic() - start < timeout:
        d = await c.execute_graphql(query=PC_QUERY, variables={"id": pc_id})
        vals = [e["node"] for e in d["CoreProposedChange"]["edges"][0]["node"]["validations"]["edges"]]
        t = await c.execute_graphql(query=TASKS_QUERY, variables={"b": branch})
        tasks = [e["node"] for e in t["InfrahubTask"]["edges"]]
        done = (len(vals) >= expected and all(v["state"]["value"] == "completed" for v in vals)
                and all(x["state"] in TERMINAL for x in tasks))
        if done:
            key = (sorted(v["display_label"] for v in vals), len(tasks))
            if first_done is None or key != seen:
                first_done, seen = time.monotonic(), key
            elif time.monotonic() - first_done >= 5:
                return first_done, [{"label": v["display_label"], "conclusion": v["conclusion"]["value"],
                                     "started": v["started_at"]["value"], "completed": v["completed_at"]["value"]}
                                    for v in vals], sorted(f"{x['workflow']}:{x['state']}" for x in tasks)
        else:
            first_done = None
        await asyncio.sleep(0.5)
    raise TimeoutError("checks did not complete")


async def wait_branch_merged(c, branch: str, timeout: float = 300) -> None:
    start = time.monotonic()
    while time.monotonic() - start < timeout:
        d = await c.execute_graphql(query='query ($n: String!) { Branch(name: $n) { status } }', variables={"n": branch})
        if d["Branch"] and d["Branch"][0]["status"] == "MERGED":
            return
        await asyncio.sleep(0.25)
    raise TimeoutError("branch not MERGED")


async def wait_regenerated(c, before: dict, expected: dict, timeout: float = 600) -> int:
    """Poll main until each affected zone artifact has a new checksum and its content holds every
    expected address. Returns the number of polls."""
    start, polls = time.monotonic(), 0
    pending = set(expected)
    while time.monotonic() - start < timeout:
        polls += 1
        arts = await lab.artifacts(c)
        for zone in list(pending):
            a = arts[zone]
            if a["checksum"] == before[zone]["checksum"]:
                continue
            content = json.loads(await lab.fetch_storage(a["storage_id"]))
            recs = {r["name"]: r["records"] for r in content["resource"]["powerdns_record"].values()}
            if all(recs.get(name) == [ip] for name, ip in expected[zone].items()):
                pending.discard(zone)
        if not pending:
            return polls
        await asyncio.sleep(0.25)
    raise TimeoutError(f"artifacts not regenerated for {sorted(pending)}")


def wait_dns(expected: dict, timeout: float = 30) -> int:
    r = dns.resolver.Resolver(configure=False)
    r.nameservers, r.port = ["127.0.0.1"], lab.DNS_PORT
    start, rounds = time.monotonic(), 0
    todo = {n: ip for z in expected.values() for n, ip in z.items()}
    while time.monotonic() - start < timeout:
        rounds += 1
        for name, ip in list(todo.items()):
            try:
                if [a.to_text() for a in r.resolve(name, "A", lifetime=2)] == [ip]:
                    del todo[name]
            except Exception:
                pass
        if not todo:
            return rounds
        time.sleep(0.2)
    raise TimeoutError(f"{len(todo)} names still wrong in DNS")


class GapProbe(threading.Thread):
    """Resolve one changed name every 10 ms during the deploy. The PowerDNS provider replaces a
    record (destroy, then create), so there can be a window with no answer."""

    def __init__(self, name, old, new):
        super().__init__(daemon=True)
        self.name, self.old, self.new = name, old, new
        self.samples, self._halt = [], threading.Event()
        self.r = dns.resolver.Resolver(configure=False)
        self.r.nameservers, self.r.port = ["127.0.0.1"], lab.DNS_PORT

    def run(self):
        while not self._halt.is_set():
            t = time.monotonic()
            try:
                ans = [a.to_text() for a in self.r.resolve(self.name, "A", lifetime=1)]
                v = "new" if ans == [self.new] else "old" if ans == [self.old] else "other"
            except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer):
                v = "none"
            except Exception:
                v = "error"
            self.samples.append((t, v))
            time.sleep(0.01)

    def stop(self):
        self._halt.set()
        self.join()

    def result(self):
        none = [t for t, v in self.samples if v == "none"]
        return {"name": self.name, "samples": len(self.samples),
                "counts": {k: sum(1 for _, v in self.samples if v == k) for k in ("old", "new", "none", "other", "error")},
                "no_answer_window_ms": round((max(none) - min(none)) * 1000, 1) if none else 0.0}


async def one_run(c, run_id: int, n: int, seed: int, how: str, warmup: bool, expected_validators: int) -> dict:
    rng = random.Random(seed * 1000 + run_id)
    d = await c.execute_graphql(query=SERVERS_QUERY)
    servers = {e["node"]["name"]["value"]: e["node"]["primary_ip"]["node"] for e in d["LabServer"]["edges"]}
    chosen = rng.sample(sorted(servers), n)
    octets = {code: octet for code, _, octet in lab.SITES}
    new_addr, expected, probes = {}, {}, {}
    for name in chosen:
        site = name.split("-")[0]
        cur = ipaddress.ip_interface(servers[name]["address"]["value"])
        host = int(str(cur.ip).split(".")[3])
        second = int(str(cur.ip).split(".")[1])
        flip = octets[site] + 100 if second == octets[site] else octets[site]
        new_addr[servers[name]["id"]] = f"10.{flip}.0.{host}/24"
        expected.setdefault(lab.zone_name(site), {})[f"{name}.{lab.zone_name(site)}."] = f"10.{flip}.0.{host}"
        probes[f"{name}.{lab.zone_name(site)}."] = (str(cur.ip), f"10.{flip}.0.{host}")
    before = await lab.artifacts(c)

    rec = {"run": run_id, "n": n, "warmup": warmup, "started": now(), "zones": sorted(expected)}
    branch = f"bench-{run_id:03d}-n{n}-{int(time.time())}"
    t0 = time.monotonic()
    await c.branch.create(branch_name=branch, sync_with_git=False, description=f"re-IP {n} servers")
    t1 = time.monotonic()
    nodes = await c.filters(kind="LabIPAddress", ids=list(new_addr), branch=branch)
    batch = await c.create_batch()
    for node in nodes:
        node.address.value = new_addr[node.id]
        batch.add(task=node.save, node=node)
    async for _ in batch.execute():
        pass
    t2 = time.monotonic()
    pc = await c.create("CoreProposedChange", name=f"Re-IP {n} servers ({branch})",
                        source_branch=branch, destination_branch="main")
    await pc.save()
    t3 = time.monotonic()
    t4, validators, tasks = await wait_checks(c, pc.id, branch, expected_validators)
    t4c = time.monotonic()
    bad = [v for v in validators if v["conclusion"] != "success"]
    if bad:
        raise RuntimeError(f"validator not successful, not merged: {bad}")
    await merge(c, pc.id, how)
    await wait_branch_merged(c, branch)
    t5 = time.monotonic()
    polls = await wait_regenerated(c, before, expected)
    t6 = time.monotonic()
    probe_name, (probe_old, probe_new) = next(iter(probes.items()))
    probe = GapProbe(probe_name, probe_old, probe_new)
    probe.start()
    dep = await lab.deploy(c)
    t7 = time.monotonic()
    probe.stop()
    rounds = wait_dns(expected)
    t8 = time.monotonic()
    rec.update({
        "ok": True, "branch": branch, "proposed_change": pc.id, "merge_via": how,
        "branch_s": t1 - t0, "edit_s": t2 - t1, "pc_create_s": t3 - t2,
        "propose_s": t3 - t0,
        "checks_s": t4 - t3,
        "merge_s": t5 - t4c,
        "regen_s": t6 - t5,
        "deploy_s": t7 - t6, "fetch_s": dep["fetch_s"], "apply_s": dep["apply_s"],
        "apply_summary": dep["apply_summary"],
        "total_to_applied_s": t7 - t0 - (t4c - t4),
        "dns_visible_s": t8 - t7,
        "regen_polls": polls, "dns_rounds": rounds,
        "validators": validators, "pipeline_tasks": tasks,
        "gap_probe": probe.result(),
    })
    return rec


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sizes", default="1,10,100")
    ap.add_argument("--repeats", type=int, default=5)
    ap.add_argument("--warmup", type=int, default=1)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--expect-validators", type=int, default=4,
                    help="data integrity, schema integrity, repository, artifact")
    ap.add_argument("--out", default=str(lab.RESULTS / "runs.jsonl"))
    a = ap.parse_args()

    lock = open(a.out + ".lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        sys.exit("another benchmark is writing to this file")

    c = lab.client()
    how = await merge_mutation(c)
    info = await c.execute_graphql(query="{ InfrahubInfo { version } }")
    stamp = {"code": lab.code_stamp(), "infrahub": info["InfrahubInfo"]["version"],
             "tofu": lab.tofu("version").stdout.splitlines()[0]}
    sizes = [int(s) for s in a.sizes.split(",")]
    plan = [(10, True)] * a.warmup + [(n, False) for _ in range(a.repeats) for n in sizes]
    print(f"stamp {stamp}, merge via {how}, {len(plan)} runs")
    for run_id, (n, warm) in enumerate(plan):
        try:
            rec = await one_run(c, run_id, n, a.seed, how, warm, a.expect_validators)
        except Exception as exc:  # recorded, never silently dropped
            rec = {"run": run_id, "n": n, "warmup": warm, "ok": False, "error": repr(exc)[:500], "started": now()}
        rec["stamp"] = stamp
        with open(a.out, "a") as f:
            f.write(json.dumps(rec) + "\n")
        if rec["ok"]:
            print(f"run {run_id} n={n}{' warmup' if warm else ''}: propose {rec['propose_s']:.1f}s "
                  f"checks {rec['checks_s']:.1f}s merge {rec['merge_s']:.1f}s regen {rec['regen_s']:.1f}s "
                  f"deploy {rec['deploy_s']:.1f}s total {rec['total_to_applied_s']:.1f}s", flush=True)
        else:
            print(f"run {run_id} n={n} FAILED: {rec['error']}", flush=True)


asyncio.run(main())

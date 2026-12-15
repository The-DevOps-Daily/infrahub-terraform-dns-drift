"""Push .infrahub.yml, the query and the transform to the local Git server, register it in
Infrahub as a read-only repository, wait for the three zone artifacts, then do the first apply."""

import asyncio
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import httpx

import lab

LOCATION = "http://gitd:8080/infra.git"


def push_repo() -> str:
    src = Path(tempfile.mkdtemp())
    for rel in [".infrahub.yml", "queries", "transforms"]:
        p = lab.ROOT / rel
        (shutil.copytree if p.is_dir() else shutil.copy)(p, src / rel)
    g = ["git", "-C", str(src), "-c", "user.name=lab", "-c", "user.email=lab@lab.test"]
    subprocess.run(["git", "init", "-q", "-b", "main", str(src)], check=True)
    subprocess.run(g + ["add", "-A"], check=True)
    subprocess.run(g + ["commit", "-q", "-m", "zone artifact"], check=True)
    subprocess.run(g + ["push", "-q", "-f", str(lab.ROOT / "infra/git/infra.git"), "main"], check=True)
    return subprocess.run(g + ["rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()


async def main():
    commit = push_repo()
    c = lab.client()
    t0 = time.monotonic()
    repo = await c.create("CoreReadOnlyRepository", name="lab-dns", location=LOCATION, ref="main")
    await repo.save(allow_upsert=True)
    print(f"repository registered, commit {commit[:10]}")

    triggered = False
    while True:
        arts = await lab.artifacts(c)
        ready = [z for z, a in arts.items() if a["status"] == "Ready"]
        if len(ready) == len(lab.SITES):
            break
        elapsed = time.monotonic() - t0
        if elapsed > 90 and not triggered:
            defs = await c.filters(kind="CoreArtifactDefinition", name__value=lab.ARTIFACT_DEF)
            if defs:
                async with httpx.AsyncClient() as h:
                    await h.post(f"{lab.ADDRESS}/api/artifact/generate/{defs[0].id}",
                                 headers={"X-INFRAHUB-KEY": lab.token()})
                triggered = True
                print("asked Infrahub to generate the artifacts")
        if elapsed > 600:
            raise SystemExit(f"artifacts not ready after 600s: {arts}")
        await asyncio.sleep(2)
    t1 = time.monotonic()
    print(f"3 zone artifacts Ready {t1 - t0:.1f}s after registering the repo (manual trigger: {triggered})")

    lab.tofu("init", "-input=false", "-no-color")
    d = await lab.deploy(c)
    print(f"first deploy: fetch {d['fetch_s']:.2f}s, apply {d['apply_s']:.1f}s, {d['apply_summary']}")
    lab.write_json(lab.RESULTS / "initial-deploy.json",
                   {"commit": commit, "artifacts_ready_s": t1 - t0, "manual_trigger": triggered, **d})


asyncio.run(main())

"""Shared helpers: Infrahub client, estate definition, artifacts, PowerDNS API, OpenTofu."""

import hashlib
import json
import os
import subprocess
import time
from pathlib import Path

import httpx
from infrahub_sdk import Config, InfrahubClient

ROOT = Path(__file__).resolve().parent.parent
TOFU_DIR = ROOT / "tofu"
RESULTS = ROOT / "results"
ADDRESS = os.environ.get("INFRAHUB_ADDRESS", "http://127.0.0.1:8000")
PDNS = "http://127.0.0.1:8081/api/v1/servers/localhost"
DNS_PORT = 5353
ARTIFACT_DEF = "zone_terraform"

# site code, city, second octet of its server subnet
SITES = [("fra", "Frankfurt", 1), ("ams", "Amsterdam", 2), ("nyc", "New York", 3)]
ROLES = [("web", 16), ("app", 12), ("db", 6), ("cache", 6)]  # 40 servers per site
SERVICES = [("api", 443, "web"), ("www", 443, "web"), ("db", 5432, "db"), ("cache", 6379, "cache")]


def env() -> dict:
    out = {}
    for line in (ROOT / "infra" / ".env").read_text().splitlines():
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def token() -> str:
    return env()["INFRAHUB_INITIAL_ADMIN_TOKEN"]


def client() -> InfrahubClient:
    return InfrahubClient(address=ADDRESS, config=Config(api_token=token(), timeout=120))


def zone_name(site: str) -> str:
    return f"{site}.lab.test"


def servers():
    """Yield (site, octet, name, role, index-in-site) for the whole estate."""
    for site, _, octet in SITES:
        idx = 0
        for role, count in ROLES:
            for n in range(1, count + 1):
                yield site, octet, f"{site}-{role}-{n:02d}", role, idx
                idx += 1


def ip_for(octet: int, idx: int, alt: bool = False) -> str:
    # The benchmark flips servers between 10.<octet>.0.x and 10.<octet+100>.0.x.
    return f"10.{octet + (100 if alt else 0)}.0.{10 + idx}/24"


def code_stamp() -> str:
    h = hashlib.sha256()
    files = sorted(
        [ROOT / ".infrahub.yml", ROOT / "tofu" / "providers.tf"]
        + list((ROOT / "schemas").glob("*"))
        + list((ROOT / "queries").glob("*"))
        + list((ROOT / "transforms").glob("*.py"))
        + list((ROOT / "scripts").glob("*.py"))
    )
    for f in files:
        h.update(f.relative_to(ROOT).as_posix().encode())
        h.update(f.read_bytes())
    return h.hexdigest()[:16]


ART_QUERY = """
query {
  CoreArtifact(definition__name__value: "%s") {
    edges { node {
      id
      status { value }
      checksum { value }
      storage_id { value }
      object { node { ... on LabDnsZone { name { value } } } }
    } }
  }
}""" % ARTIFACT_DEF


async def artifacts(c: InfrahubClient, branch: str = "main") -> dict:
    """zone name -> {id, status, checksum, storage_id} for the zone artifacts on a branch."""
    data = await c.execute_graphql(query=ART_QUERY, branch_name=branch)
    out = {}
    for e in data["CoreArtifact"]["edges"]:
        n = e["node"]
        zone = n["object"]["node"]["name"]["value"]
        out[zone] = {
            "id": n["id"],
            "status": n["status"]["value"],
            "checksum": n["checksum"]["value"],
            "storage_id": n["storage_id"]["value"],
        }
    return out


async def fetch_storage(storage_id: str) -> bytes:
    async with httpx.AsyncClient(timeout=60) as h:
        r = await h.get(f"{ADDRESS}/api/storage/object/{storage_id}", headers={"X-INFRAHUB-KEY": token()})
        r.raise_for_status()
        return r.content


def tf_file(zone: str) -> Path:
    return TOFU_DIR / f"zone_{zone.replace('.', '_')}.tf.json"


def tofu(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    e = dict(os.environ, PDNS_API_KEY=env()["PDNS_API_KEY"], TF_IN_AUTOMATION="1")
    p = subprocess.run(["tofu", f"-chdir={TOFU_DIR}", *args], capture_output=True, text=True, env=e)
    if check and p.returncode != 0:
        raise RuntimeError(f"tofu {' '.join(args)} failed ({p.returncode}): {p.stderr[-2000:]}")
    return p


async def deploy(c: InfrahubClient) -> dict:
    """Fetch every zone artifact from main, write it as *.tf.json, run tofu apply."""
    t0 = time.monotonic()
    arts = await artifacts(c)
    for zone, a in arts.items():
        tf_file(zone).write_bytes(await fetch_storage(a["storage_id"]))
    t1 = time.monotonic()
    p = tofu("apply", "-auto-approve", "-input=false", "-no-color")
    t2 = time.monotonic()
    summary = next((l for l in p.stdout.splitlines() if l.startswith("Apply complete")), "")
    return {"fetch_s": t1 - t0, "apply_s": t2 - t1, "apply_summary": summary}


def pdns_headers() -> dict:
    return {"X-API-Key": env()["PDNS_API_KEY"]}


def pdns_zone(zone: str) -> list:
    r = httpx.get(f"{PDNS}/zones/{zone}.", headers=pdns_headers(), timeout=30)
    r.raise_for_status()
    return r.json()["rrsets"]


def pdns_patch(zone: str, rrsets: list) -> None:
    r = httpx.patch(f"{PDNS}/zones/{zone}.", headers=pdns_headers(), json={"rrsets": rrsets}, timeout=30)
    r.raise_for_status()


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2) + "\n")

"""Offline tests for the zone transform: no Infrahub needed.

    python3 tests/test_zone_terraform.py

Checks that a TXT value containing "${...}" or "%{...}" is rendered literally ("$${", "%%{"),
which OpenTofu's JSON syntax reads as a plain "${" / "%{" instead of an interpolation, and that
bad record names, CNAME targets and control characters are rejected (the artifact then fails,
so the proposed change shows a failed Artifact Validator instead of shipping the value)."""

import asyncio
import json
import sys
import types
from pathlib import Path

try:
    import infrahub_sdk.transforms  # noqa: F401
except ImportError:  # run without the SDK installed
    sdk = types.ModuleType("infrahub_sdk")
    sdk.transforms = types.ModuleType("infrahub_sdk.transforms")
    sdk.transforms.InfrahubTransform = object
    sys.modules.update({"infrahub_sdk": sdk, "infrahub_sdk.transforms": sdk.transforms})

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "transforms"))
from zone_terraform import ZoneTerraform  # noqa: E402


def rec(name, rtype="A", target=None, address=None, ttl=None):
    return {"node": {
        "name": {"value": name}, "type": {"value": rtype}, "ttl": {"value": ttl},
        "target": {"value": target},
        "address": {"node": {"address": {"value": address}} if address else None},
    }}


def zone(*records, name="fra.lab.test"):
    return {"LabDnsZone": {"edges": [{"node": {
        "name": {"value": name}, "default_ttl": {"value": 300},
        "records": {"edges": list(records)},
    }}]}}


def render(data):
    return asyncio.run(ZoneTerraform.transform(None, data))


def rejects(data, text):
    try:
        render(data)
    except ValueError as e:
        assert text in str(e), e
        return
    raise AssertionError(f"accepted: {data}")


# 1. Interpolation and template sequences are rendered literally.
out = render(zone(rec("note", "TXT", target='owner=${file("/etc/passwd")} %{ if true }x%{ endif }')))
txt = out["resource"]["powerdns_record"]["fra_lab_test__note__TXT"]["records"][0]
assert txt == '"owner=$${file(\\"/etc/passwd\\")} %%{ if true }x%%{ endif }"', txt
assert "${" not in txt.replace("$${", "") and "%{" not in txt.replace("%%{", "")

# 2. Normal records are unchanged by the escaping.
out = render(zone(rec("fra-web-01", address="10.1.0.10/24"), rec("api", "CNAME", target="fra-web-01.fra.lab.test")))
r = out["resource"]["powerdns_record"]
assert r["fra_lab_test__fra_web_01__A"]["records"] == ["10.1.0.10"]
assert r["fra_lab_test__api__CNAME"]["records"] == ["fra-web-01.fra.lab.test."]

# 3. Bad names, targets and control characters are rejected.
rejects(zone(rec("web${var.x}", address="10.1.0.10/24")), "record name")
rejects(zone(rec("Web_01", address="10.1.0.10/24")), "record name")
rejects(zone(rec("-web", address="10.1.0.10/24")), "record name")
rejects(zone(rec("api", "CNAME", target="x.${path.module}")), "CNAME target")
rejects(zone(rec("api", "CNAME", target="${var.x}")), "CNAME target")
rejects(zone(rec("app\n", address="10.1.0.10/24")), "record name")
rejects(zone(rec("api", "CNAME", target="fra-web-01.fra.lab.test\n")), "CNAME target")
rejects(zone(rec("note", "TXT", target="line1\nline2")), "control characters")
rejects(zone(name="lab${x}.test"), "zone")

print(json.dumps({"ok": True, "checks": 12}))

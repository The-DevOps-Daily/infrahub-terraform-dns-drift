"""Render one DNS zone from Infrahub as OpenTofu/Terraform JSON (main.tf.json style)."""

import ipaddress
import re

from infrahub_sdk.transforms import InfrahubTransform

LABEL = re.compile(r"(?!-)[a-z0-9-]{1,63}(?<!-)")  # used with fullmatch()
CONTROL = re.compile(r"[\x00-\x1f\x7f]")


def tf_key(text: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_]", "_", text)


def tf_literal(text: str) -> str:
    # Strings in *.tf.json are templates: "${...}" and "%{...}" would be evaluated by OpenTofu.
    # "$${" and "%%{" render as a literal "${" and "%{".
    return text.replace("${", "$${").replace("%{", "%%{")


def check_name(name: str, what: str) -> str:
    """Accept a DNS name made of lowercase labels (a trailing dot is allowed)."""
    check_text(name, what)
    labels = name.rstrip(".").split(".")
    if len(name.rstrip(".")) > 253 or not all(LABEL.fullmatch(l) for l in labels):
        raise ValueError(f"{what} is not a valid DNS name: {name!r}")
    return name


def check_text(value: str, what: str) -> str:
    if CONTROL.search(value):
        raise ValueError(f"{what} contains control characters: {value!r}")
    return value


class ZoneTerraform(InfrahubTransform):
    query = "zone_records"

    async def transform(self, data):
        zone = data["LabDnsZone"]["edges"][0]["node"]
        fqdn = check_name(zone["name"]["value"], "zone").rstrip(".") + "."
        zkey = tf_key(zone["name"]["value"])
        default_ttl = int(zone["default_ttl"]["value"] or 300)

        records = {}
        for edge in zone["records"]["edges"]:
            rec = edge["node"]
            name = check_name(rec["name"]["value"], "record name")
            rtype = rec["type"]["value"]
            if rtype == "A":
                addr = (rec["address"]["node"] or {}).get("address", {}).get("value")
                if not addr:
                    continue
                values = [str(ipaddress.ip_interface(addr).ip)]
            elif rtype == "CNAME":
                values = [check_name(rec["target"]["value"], f"CNAME target of {name}").rstrip(".") + "."]
            elif rtype == "TXT":
                txt = check_text(rec["target"]["value"], f"TXT value of {name}")
                values = ['"%s"' % txt.replace("\\", "\\\\").replace('"', '\\"')]
            else:
                continue
            records[tf_key(f"{zkey}__{name}__{rtype}")] = {
                "zone": "${powerdns_zone.%s.name}" % zkey,
                "name": tf_literal(f"{name}.{fqdn}"),
                "type": rtype,
                "ttl": int(rec["ttl"]["value"] or default_ttl),
                "records": [tf_literal(v) for v in values],
            }

        return {
            "resource": {
                "powerdns_zone": {
                    zkey: {"name": tf_literal(fqdn), "kind": "Native", "nameservers": [tf_literal(f"ns1.{fqdn}")]}
                },
                # Sorted keys keep the artifact byte-stable, so its checksum only
                # changes when a record changes.
                "powerdns_record": dict(sorted(records.items())),
            }
        }

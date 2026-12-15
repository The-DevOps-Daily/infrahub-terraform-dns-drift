"""Render one DNS zone from Infrahub as OpenTofu/Terraform JSON (main.tf.json style)."""

import ipaddress
import re

from infrahub_sdk.transforms import InfrahubTransform


def tf_key(text: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_]", "_", text)


class ZoneTerraform(InfrahubTransform):
    query = "zone_records"

    async def transform(self, data):
        zone = data["LabDnsZone"]["edges"][0]["node"]
        fqdn = zone["name"]["value"].rstrip(".") + "."
        zkey = tf_key(zone["name"]["value"])
        default_ttl = zone["default_ttl"]["value"] or 300

        records = {}
        for edge in zone["records"]["edges"]:
            rec = edge["node"]
            name = rec["name"]["value"]
            rtype = rec["type"]["value"]
            if rtype == "A":
                addr = (rec["address"]["node"] or {}).get("address", {}).get("value")
                if not addr:
                    continue
                values = [str(ipaddress.ip_interface(addr).ip)]
            elif rtype == "CNAME":
                values = [rec["target"]["value"].rstrip(".") + "."]
            elif rtype == "TXT":
                values = ['"%s"' % rec["target"]["value"]]
            else:
                continue
            records[tf_key(f"{zkey}__{name}__{rtype}")] = {
                "zone": "${powerdns_zone.%s.name}" % zkey,
                "name": f"{name}.{fqdn}",
                "type": rtype,
                "ttl": rec["ttl"]["value"] or default_ttl,
                "records": values,
            }

        return {
            "resource": {
                "powerdns_zone": {
                    zkey: {"name": fqdn, "kind": "Native", "nameservers": [f"ns1.{fqdn}"]}
                },
                # Sorted keys keep the artifact byte-stable, so its checksum only
                # changes when a record changes.
                "powerdns_record": dict(sorted(records.items())),
            }
        }

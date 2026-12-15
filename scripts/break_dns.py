"""Introduce drift outside Infrahub, the way a hurried hotfix would.

  change     point fra-web-03 at 192.0.2.66 directly in PowerDNS
  add        add debug-tmp.fra.lab.test A 192.0.2.99 directly in PowerDNS
  delete     delete ams-db-02.ams.lab.test directly in PowerDNS
  hand-edit  edit the generated zone_nyc_lab_test.tf.json (TTL of nyc-app-01 to 60)

Usage: break_dns.py change add delete hand-edit"""

import json
import sys

import lab


def change():
    lab.pdns_patch("fra.lab.test", [{"name": "fra-web-03.fra.lab.test.", "type": "A", "ttl": 300,
                                     "changetype": "REPLACE", "records": [{"content": "192.0.2.66", "disabled": False}]}])


def add():
    lab.pdns_patch("fra.lab.test", [{"name": "debug-tmp.fra.lab.test.", "type": "A", "ttl": 60,
                                     "changetype": "REPLACE", "records": [{"content": "192.0.2.99", "disabled": False}]}])


def delete():
    lab.pdns_patch("ams.lab.test", [{"name": "ams-db-02.ams.lab.test.", "type": "A", "changetype": "DELETE"}])


def hand_edit():
    f = lab.tf_file("nyc.lab.test")
    doc = json.loads(f.read_text())
    doc["resource"]["powerdns_record"]["nyc_lab_test__nyc_app_01__A"]["ttl"] = 60
    f.write_text(json.dumps(doc))


ACTIONS = {"change": change, "add": add, "delete": delete, "hand-edit": hand_edit}

if __name__ == "__main__":
    if not sys.argv[1:] or any(a not in ACTIONS for a in sys.argv[1:]):
        sys.exit(__doc__)
    for a in sys.argv[1:]:
        ACTIONS[a]()
        print(f"drift introduced: {a}")

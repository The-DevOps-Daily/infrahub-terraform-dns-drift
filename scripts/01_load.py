"""Load the schema and the demo estate into Infrahub main: 3 sites, 120 servers, 120 IPs,
3 zones, 132 DNS records, 12 services, and the dns_zones group the artifact targets."""

import asyncio
import subprocess
import time

import lab


async def save_all(c, nodes):
    batch = await c.create_batch()
    for n in nodes:
        batch.add(task=n.save, node=n, allow_upsert=True)
    async for _ in batch.execute():
        pass


async def main():
    t0 = time.monotonic()
    e = dict(INFRAHUB_ADDRESS=lab.ADDRESS, INFRAHUB_API_TOKEN=lab.token(), PATH="/usr/bin:/bin")
    subprocess.run([str(lab.ROOT / ".venv/bin/infrahubctl"), "schema", "load", str(lab.ROOT / "schemas/lab.yml"), "--wait", "30"],
                   check=True, env=e)
    t1 = time.monotonic()

    c = lab.client()
    sites = {}
    for code, city, _ in lab.SITES:
        sites[code] = await c.create("LabSite", name=code, city=city)
    await save_all(c, sites.values())

    ips, srv = {}, {}
    for site, octet, name, role, idx in lab.servers():
        ips[name] = await c.create("LabIPAddress", address=lab.ip_for(octet, idx))
    await save_all(c, ips.values())
    for site, octet, name, role, idx in lab.servers():
        srv[name] = await c.create("LabServer", name=name, role=role, site=sites[site], primary_ip=ips[name])
    await save_all(c, srv.values())

    zones = {}
    for code, _, _ in lab.SITES:
        zones[code] = await c.create("LabDnsZone", name=lab.zone_name(code), default_ttl=300, site=sites[code])
    await save_all(c, zones.values())

    records = []
    for site, octet, name, role, idx in lab.servers():
        records.append(await c.create("LabDnsRecord", name=name, type="A", zone=zones[site], address=ips[name]))
    services = []
    for code, _, _ in lab.SITES:
        for svc, port, role in lab.SERVICES:
            members = [srv[n] for s, _, n, r, _ in lab.servers() if s == code and r == role]
            services.append(await c.create("LabService", name=f"{code}-{svc}", port=port, servers=members))
            records.append(await c.create("LabDnsRecord", name=svc, type="CNAME", zone=zones[code],
                                          target=f"{members[0].name.value}.{lab.zone_name(code)}"))
    await save_all(c, records)
    await save_all(c, services)

    group = await c.create("CoreStandardGroup", name="dns_zones", members=list(zones.values()))
    await group.save(allow_upsert=True)
    t2 = time.monotonic()
    print(f"schema {t1 - t0:.1f}s, data {t2 - t1:.1f}s: {len(sites)} sites, {len(srv)} servers, "
          f"{len(ips)} IPs, {len(zones)} zones, {len(records)} records, {len(services)} services")


asyncio.run(main())

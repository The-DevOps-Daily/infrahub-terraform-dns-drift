import asyncio, importlib.util, sys, json
sys.path.insert(0, "scripts")
import lab
spec = importlib.util.spec_from_file_location("bench", "scripts/04_bench.py")
b = importlib.util.module_from_spec(spec); sys.argv=["x"]
src = open("scripts/04_bench.py").read().replace("asyncio.run(main())", "")
exec(compile(src, "bench", "exec"), b.__dict__)
async def m():
    c = lab.client()
    old = await c.branch.get("re-ip-fra-web-01-03")
    await c.branch.delete("re-ip-fra-web-01-03")
    br = "move-fra-web-01-03"
    await c.branch.create(branch_name=br, sync_with_git=False, description="Move fra-web-01..03 to the new subnet")
    srv = await c.filters(kind="LabServer", name__values=["fra-web-01","fra-web-02","fra-web-03"], branch=br, prefetch_relationships=True)
    nodes = []
    for s_ in srv:
        ip = await c.get(kind="LabIPAddress", id=s_.primary_ip.id, branch=br)
        cur = str(ip.address.value)
        ip.address.value = cur.replace("10.1.0.", "10.101.0.") if cur.startswith("10.1.0.") else cur.replace("10.101.0.", "10.1.0.")
        await ip.save(); nodes.append((s_.name.value, cur, str(ip.address.value)))
    print(nodes)
    pc = await c.create("CoreProposedChange", name="Re-address fra-web-01..03", source_branch=br, destination_branch="main")
    await pc.save()
    t, vals, tasks = await b.wait_checks(c, pc.id, br, 4)
    print(json.dumps({"pc": pc.id, "branch": br, "validators": vals, "edited": len(nodes)}))
asyncio.run(m())

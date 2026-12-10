#!/usr/bin/env python3
"""单元 7（一个功能点）：close/open 重建的容器为什么 +30s 被 SIGKILL(137)？

手段：docker events 全程监听 + 死容器验尸（OOMKilled / 内存上限 / Mounts 对照）。
对照设计：先跑 plain stop→start（X08 形态，已知好的），再跑 close→open→start（坏的）。
"""
import json
import re
import subprocess
import sys
import threading
import time

sys.path.insert(0, "/home/yueguobin/myCode/GNS3/gns3-api-mcp-test/docker33")
import matrix as M  # noqa: E402
import xrd_telnet  # noqa: E402,F401
from netmiko import ConnectHandler  # noqa: E402

HOSTNAME = "xrd33"
EV_LOG = "/tmp/unit7-events.log"

def session(port, cmds):
    conn = ConnectHandler(device_type="gns3_xrd_telnet", host="127.0.0.1", port=port,
                          username="admin", password="cisco", timeout=60)
    for c in cmds:
        conn.send_command_timing(c, delay_factor=3, max_loops=1200, read_timeout=90)
    conn.disconnect()

def inspect_full(c):
    rc, o = M.sh(["docker", "inspect", c])
    if rc != 0:
        return None
    try:
        d = json.loads(o)[0]
    except Exception:
        return None
    return {
        "State": {k: d["State"].get(k) for k in ("Status", "ExitCode", "OOMKilled", "Error", "FinishedAt")},
        "Memory": d["HostConfig"].get("Memory"),
        "MemorySwap": d["HostConfig"].get("MemorySwap"),
        "Mounts": [(m.get("Destination"), "bind" if m.get("Type") == "bind" else m.get("Type")) for m in d.get("Mounts", [])],
        "Privileged": d["HostConfig"].get("Privileged"),
    }

def events_watch():
    with open(EV_LOG, "w") as f:
        subprocess.run(["docker", "events", "--format", "{{.TimeNano}} {{.Action}} {{.Actor.Attributes.name}} {{.Actor.Attributes.exitCode}}"],
                       stdout=f, stderr=subprocess.DEVNULL, timeout=400)

st, tl = M.api("GET", "/templates")
tid = next(t["template_id"] for t in tl if t["name"] == "XRd Control Plane")
st, proj = M.api("POST", "/projects", {"name": f"unit7-kill-{time.strftime('%H%M%S')}", "auto_close": False})
pid = proj["project_id"]
st, node = M.api("POST", f"/projects/{pid}/templates/{tid}", {"x": 0, "y": 0})
nid, name = node["node_id"], node["name"]
M.api("PUT", f"/projects/{pid}/nodes/{nid}", {"console_type": "telnet"})
M.api("POST", f"/projects/{pid}/nodes/{nid}/start")
stn, n = M.api("GET", f"/projects/{pid}/nodes/{nid}")
port = n["console"]
print(f"setup: project={pid} port={port}", flush=True)
time.sleep(60)
c = M.container_of(name, pid)

t = threading.Thread(target=events_watch, daemon=True)
t.start()
t0 = time.time_ns()

try:
    session(port, ["configure", f"hostname {HOSTNAME}", "commit", "end"])
    print("首启 commit OK", flush=True)
except Exception as e:
    print(f"首启 FAIL: {repr(e)[:150]}", flush=True)

print("\n== 对照组：plain stop→start（X08 形态） ==", flush=True)
M.api("POST", f"/projects/{pid}/nodes/{nid}/stop")
M.api("POST", f"/projects/{pid}/nodes/{nid}/start")
time.sleep(40)
s = M.inspect_state(c)
print(f"  对照组 +40s 容器={s}", flush=True)
print(f"  对照组 inspect: {json.dumps(inspect_full(c))[:300]}", flush=True)

print("\n== 实验组：stop→close→open→start ==", flush=True)
M.api("POST", f"/projects/{pid}/nodes/{nid}/stop")
time.sleep(2)
M.api("POST", f"/projects/{pid}/close")
c2 = M.container_of(name, pid)   # close 后容器名（可能同名新容器）
print(f"  close 后容器: {c2} inspect={M.inspect_state(c2)}", flush=True)
M.api("POST", f"/projects/{pid}/open")
M.api("POST", f"/projects/{pid}/nodes/{nid}/start")
kill_t = None
end = time.time() + 120
while time.time() < end:
    s = M.inspect_state(c2)
    tag = time.strftime("%H:%M:%S")
    if s is None:
        print(f"  [{tag}] 容器没了", flush=True); break
    if s["status"] == "exited":
        kill_t = time.time()
        print(f"  [{tag}] 容器死: {s}", flush=True)
        break
    time.sleep(5)
else:
    print(f"  120s 仍运行（未复现）", flush=True)

if kill_t:
    time.sleep(1)
    print(f"\n== 验尸 ==", flush=True)
    print(json.dumps(inspect_full(c2), indent=1)[:600], flush=True)

print("\n== docker events（本容器相关） ==", flush=True)
try:
    with open(EV_LOG) as f:
        for line in f:
            if name.split("-")[0] in line or "XRd" in line:
                tns = int(line.split()[0])
                if tns > t0:
                    print("  " + line.strip()[:160], flush=True)
except FileNotFoundError:
    print("  (no events log)", flush=True)

M.api("DELETE", f"/projects/{pid}")
print("cleanup done", flush=True)

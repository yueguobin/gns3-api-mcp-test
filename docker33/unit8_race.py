#!/usr/bin/env python3
"""单元 8（一个功能点）：复刻单元 6 序列抓 137 竞态——复现则验尸，不复现则定性非确定。

单元 6 原样时序：首启 commit → 显式 stop → close → open → start → sleep 30 → 查状态。
加法医包：docker events 后台、死容器即时验尸（OOMKilled/Error）、重建容器 Mounts/Env 对照。
轮询按名字实时重查（不预抓容器名，避开 destroy→create 间隙）。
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
EV_LOG = "/tmp/unit8-events.log"

def session(port, cmds):
    conn = ConnectHandler(device_type="gns3_xrd_telnet", host="127.0.0.1", port=port,
                          username="admin", password="cisco", timeout=60)
    for c in cmds:
        conn.send_command_timing(c, delay_factor=3, max_loops=1200, read_timeout=90)
    conn.disconnect()

def container_name(pid):
    rc, o = M.sh(["docker", "ps", "-a", "--format", "{{.Names}}"])
    for line in o.splitlines():
        if line.endswith("." + pid) and "XRdControlPlane" in line:
            return line
    return None

def inspect_brief(c):
    rc, o = M.sh(["docker", "inspect", c])
    if rc != 0:
        return None
    try:
        d = json.loads(o)[0]
        return {
            "Status": d["State"].get("Status"), "ExitCode": d["State"].get("ExitCode"),
            "OOMKilled": d["State"].get("OOMKilled"), "Error": d["State"].get("Error"),
            "nMounts": len(d.get("Mounts", [])),
            "mount_dests": sorted(m.get("Destination") for m in d.get("Mounts", [])),
            "Env_tail": [e for e in d["Config"].get("Env", []) if "XR_" in e or "GNS3_" in e][:8],
        }
    except Exception:
        return None

def events_watch():
    with open(EV_LOG, "w") as f:
        subprocess.run(["docker", "events", "--format", "{{.TimeNano}} {{.Action}} {{.Actor.Attributes.name}} {{.Actor.Attributes.exitCode}}"],
                       stdout=f, stderr=subprocess.DEVNULL, timeout=420)

st, tl = M.api("GET", "/templates")
tid = next(t["template_id"] for t in tl if t["name"] == "XRd Control Plane")
st, proj = M.api("POST", "/projects", {"name": f"unit8-race-{time.strftime('%H%M%S')}", "auto_close": False})
pid = proj["project_id"]
st, node = M.api("POST", f"/projects/{pid}/templates/{tid}", {"x": 0, "y": 0})
nid, name = node["node_id"], node["name"]
M.api("PUT", f"/projects/{pid}/nodes/{nid}", {"console_type": "telnet"})
M.api("POST", f"/projects/{pid}/nodes/{nid}/start")
stn, n = M.api("GET", f"/projects/{pid}/nodes/{nid}")
port = n["console"]
print(f"setup: project={pid} port={port}", flush=True)
time.sleep(60)

t0 = time.time_ns()
threading.Thread(target=events_watch, daemon=True).start()

try:
    session(port, ["configure", f"hostname {HOSTNAME}", "commit", "end"])
    print("首启 commit OK", flush=True)
except Exception as e:
    print(f"首启 FAIL: {repr(e)[:150]}", flush=True)

c0 = container_name(pid)
print(f"原容器: {c0}", flush=True)
print(f"原容器 inspect: {json.dumps(inspect_brief(c0))[:400]}", flush=True)

M.api("POST", f"/projects/{pid}/nodes/{nid}/stop")
M.api("POST", f"/projects/{pid}/close")
M.api("POST", f"/projects/{pid}/open")
M.api("POST", f"/projects/{pid}/nodes/{nid}/start")
print("序列完毕（stop→close→open→start），开始 90s 监视...", flush=True)

verdict = None
end = time.time() + 90
while time.time() < end:
    cn = container_name(pid)
    s = M.inspect_state(cn) if cn else None
    tag = time.strftime("%H:%M:%S")
    if cn is None:
        print(f"  [{tag}] 容器不存在（名字都没了）", flush=True)
    elif s["status"] == "exited":
        print(f"  [{tag}] exited: {s}", flush=True)
        verdict = s
        break
    elif s["status"] == "running":
        pass  # 静默轮询，死亡才打印
    time.sleep(3)

if verdict:
    cn = container_name(pid)
    print("\n== 验尸 ==", flush=True)
    print(json.dumps(inspect_brief(cn), indent=1)[:700], flush=True)
else:
    cn = container_name(pid)
    print(f"\n90s 未复现死亡，容器={cn}", flush=True)
    print(f"重建容器 inspect: {json.dumps(inspect_brief(cn))[:500]}", flush=True)
    try:
        o = session(port, ["show running-config"])
        print(f"登录={'OK' if 'hostname' in o else '?'} hostname={'在' if re.search(rf'^hostname {HOSTNAME}', o, re.M) else '不在'}", flush=True)
    except Exception as e:
        print(f"登录 FAIL: {repr(e)[:200]}", flush=True)

print("\n== docker events（close 之后的） ==", flush=True)
try:
    with open(EV_LOG) as f:
        for line in f:
            tns = int(line.split()[0]) if line.split()[0].isdigit() else 0
            if tns > t0 and any(a in line for a in ("kill", "die", "destroy", "create", "oom", "start")):
                    print("  " + line.strip()[:150], flush=True)
except FileNotFoundError:
    print("  (no events)", flush=True)

M.api("DELETE", f"/projects/{pid}")
print("cleanup done", flush=True)

#!/usr/bin/env python3
"""单元 9（一个功能点）：按状态判据走 close/open 全环。

判据纪律：每步 204/200 后轮询真实状态到目标态 + 落定缓冲，不 sleep 猜时机。
  stop  : node=stopped 且 容器 exited
  close : project=closed 且 容器从 docker ps 消失
  open  : project=opened 且 重建容器出现（created 即可）
  start : node=started → 容器 running → XR CLI 应答
验证：重启后登录 + username admin + hostname 存活。
"""
import re
import sys
import time

sys.path.insert(0, "/home/yueguobin/myCode/GNS3/gns3-api-mcp-test/docker33")
import matrix as M  # noqa: E402
import xrd_telnet  # noqa: E402,F401
from netmiko import ConnectHandler  # noqa: E402

HOSTNAME = "xrd33"
SETTLE = 4

def session(port, cmds):
    conn = ConnectHandler(device_type="gns3_xrd_telnet", host="127.0.0.1", port=port,
                          username="admin", password="cisco", timeout=60)
    outs = []
    for c in cmds:
        outs.append(conn.send_command_timing(c, delay_factor=3, max_loops=1200, read_timeout=90) or "")
    conn.disconnect()
    return "\n".join(outs).replace("\r\n", "\n").replace("\r", "\n")

def container_name(pid):
    rc, o = M.sh(["docker", "ps", "-a", "--format", "{{.Names}}"])
    for line in o.splitlines():
        if line.endswith("." + pid) and "XRdControlPlane" in line:
            return line
    return None

def wait_node_stopped(pid, nid, cn, max_s=60):
    end = time.time() + max_s
    while time.time() < end:
        stn, n = M.api("GET", f"/projects/{pid}/nodes/{nid}")
        api_ok = stn == 200 and n.get("status") == "stopped"
        s = M.inspect_state(cn) if cn else None
        docker_ok = s is not None and s["status"] == "exited"
        if api_ok and docker_ok:
            return True
        time.sleep(2)
    return False

def wait_project(pid, want, max_s=60):
    end = time.time() + max_s
    while time.time() < end:
        stp, p = M.api("GET", f"/projects/{pid}")
        if stp == 200 and p.get("status") == want:
            return True
        time.sleep(2)
    return False

def wait_container_gone(cn, max_s=60):
    end = time.time() + max_s
    while time.time() < end:
        if container_name(pid) is None:
            return True
        time.sleep(2)
    return False

def wait_container_back(max_s=60):
    end = time.time() + max_s
    while time.time() < end:
        cn = container_name(pid)
        if cn:
            s = M.inspect_state(cn)
            if s and s["status"] in ("created", "exited", "running"):
                return cn
        time.sleep(2)
    return None

def xr_ready(port, cn, max_s=300):
    end = time.time() + max_s
    while time.time() < end:
        s = M.inspect_state(cn) if cn else None
        if s is None or s["status"] != "running":
            return False
        try:
            o = session(port, ["show version"])
            if "IOS XR" in o:
                return True
        except Exception:
            pass
        time.sleep(20)
    return False

st, tl = M.api("GET", "/templates")
tid = next(t["template_id"] for t in tl if t["name"] == "XRd Control Plane")
st, proj = M.api("POST", "/projects", {"name": f"unit9-paced-{time.strftime('%H%M%S')}", "auto_close": False})
pid = proj["project_id"]
st, node = M.api("POST", f"/projects/{pid}/templates/{tid}", {"x": 0, "y": 0})
nid, name = node["node_id"], node["name"]
M.api("PUT", f"/projects/{pid}/nodes/{nid}", {"console_type": "telnet"})
M.api("POST", f"/projects/{pid}/nodes/{nid}/start")
stn, n = M.api("GET", f"/projects/{pid}/nodes/{nid}")
port = n["console"]
cn = wait_container_back(30)
print(f"setup: project={pid} port={port} 容器={cn}", flush=True)
print(f"首启 XR ready: {xr_ready(port, cn, 300)}", flush=True)

try:
    o = session(port, ["configure", f"hostname {HOSTNAME}", "commit", "end"])
    o = session(port, ["show running-config"])
    print(f"commit: hostname={'在' if re.search(rf'^hostname {HOSTNAME}', o, re.M) else '不在'}", flush=True)
except Exception as e:
    print(f"commit FAIL: {repr(e)[:200]}", flush=True)

print("\n== stop：node=stopped 且 容器 exited ==", flush=True)
t0 = time.time()
M.api("POST", f"/projects/{pid}/nodes/{nid}/stop")
ok1 = wait_node_stopped(pid, nid, container_name(pid), 60)
print(f"  stop 落地={ok1} 耗时={round(time.time()-t0,1)}s", flush=True)
time.sleep(SETTLE)

print("== close：project=closed 且 容器消失 ==", flush=True)
t1 = time.time()
stc, _ = M.api("POST", f"/projects/{pid}/close")
ok2 = wait_project(pid, "closed", 60)
ok3 = wait_container_gone(container_name(pid), 60)
print(f"  close http={stc} project=closed={ok2} 容器消失={ok3} 耗时={round(time.time()-t1,1)}s", flush=True)
time.sleep(SETTLE)

print("== open：project=opened 且 重建容器出现 ==", flush=True)
t2 = time.time()
sto, _ = M.api("POST", f"/projects/{pid}/open")
ok4 = wait_project(pid, "opened", 60)
cn2 = wait_container_back(60)
print(f"  open http={sto} project=opened={ok4} 容器={cn2}({M.inspect_state(cn2) if cn2 else None}) 耗时={round(time.time()-t2,1)}s", flush=True)
time.sleep(SETTLE)

print("== start：node=started → 容器 running → XR CLI ==", flush=True)
t3 = time.time()
sts, _ = M.api("POST", f"/projects/{pid}/nodes/{nid}/start")
stn, n = M.api("GET", f"/projects/{pid}/nodes/{nid}")
print(f"  start http={sts} node={n.get('status')} 容器={M.inspect_state(cn2) if cn2 else None} 耗时={round(time.time()-t3,1)}s", flush=True)
ok5 = xr_ready(port, cn2, 420)
print(f"  XR CLI 就绪={ok5}", flush=True)

print("\n== 终态验证 ==", flush=True)
try:
    o = session(port, ["show running-config"])
    uname = re.search(r"^username admin", o, re.M)
    host = re.search(rf"^hostname {HOSTNAME}", o, re.M)
    print(f"  登录={'OK' if uname or host else 'FAIL'} username admin={'在' if uname else '不在'} hostname={'在' if host else '不在'}", flush=True)
except Exception as e:
    print(f"  登录 FAIL: {repr(e)[:300]}", flush=True)

M.api("DELETE", f"/projects/{pid}")
print("cleanup done", flush=True)

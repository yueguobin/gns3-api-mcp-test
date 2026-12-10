#!/usr/bin/env python3
"""单元 6（一个功能点）：X09 修法序列 = 显式 stop → close → open → start。

顺带观察两件事：①显式 stop 的同步时长（用户实测口径 ~10s）②close 对已停节点
的行为 + 停机到底何时落地（上一轮 close 后 90s 未 exited 的疑案）。
"""
import re
import sys
import time

sys.path.insert(0, "/home/yueguobin/myCode/GNS3/gns3-api-mcp-test/docker33")
import matrix as M  # noqa: E402
import xrd_telnet  # noqa: E402,F401
from netmiko import ConnectHandler  # noqa: E402

HOSTNAME = "xrd33"

def session(port, cmds):
    conn = ConnectHandler(device_type="gns3_xrd_telnet", host="127.0.0.1", port=port,
                          username="admin", password="cisco", timeout=60)
    outs = []
    for c in cmds:
        outs.append(f"%% {c}\n" + (conn.send_command_timing(c, delay_factor=3, max_loops=1200, read_timeout=90) or ""))
    conn.disconnect()
    return "\n".join(outs).replace("\r\n", "\n").replace("\r", "\n")

st, tl = M.api("GET", "/templates")
tid = next(t["template_id"] for t in tl if t["name"] == "XRd Control Plane")
st, proj = M.api("POST", "/projects", {"name": f"unit6-co-{time.strftime('%H%M%S')}", "auto_close": False})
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
try:
    o = session(port, ["configure", f"hostname {HOSTNAME}", "commit", "end"])
    o = session(port, ["show running-config"])
    print(f"首启 commit: hostname={'在' if re.search(rf'^hostname {HOSTNAME}', o, re.M) else '不在'}", flush=True)
except Exception as e:
    print(f"首启 FAIL: {repr(e)[:200]}", flush=True)

# 显式 stop（用户实测：同步 ~10s，返回即 exited）
t0 = time.time()
st, _ = M.api("POST", f"/projects/{pid}/nodes/{nid}/stop")
d = round(time.time() - t0, 1)
s = M.inspect_state(c)
print(f"显式 stop: http={st} API阻塞={d}s 容器={s}", flush=True)

# close（观察对已停节点行为）
t1 = time.time()
stc, _ = M.api("POST", f"/projects/{pid}/close")
print(f"close: http={stc} 耗时={round(time.time()-t1,1)}s 容器={M.inspect_state(c)}", flush=True)

# open
t2 = time.time()
sto, _ = M.api("POST", f"/projects/{pid}/open")
print(f"open: http={sto} 耗时={round(time.time()-t2,1)}s 容器={M.inspect_state(c)}", flush=True)

# start
t3 = time.time()
sts, _ = M.api("POST", f"/projects/{pid}/nodes/{nid}/start")
print(f"start: http={sts} 耗时={round(time.time()-t3,1)}s", flush=True)
time.sleep(30)
s = M.inspect_state(c)
print(f"start+30s 容器={s}", flush=True)

try:
    o = session(port, ["show running-config"])
    uname = re.search(r"^username admin", o, re.M)
    host = re.search(rf"^hostname {HOSTNAME}", o, re.M)
    print(f"重启后: 登录={'OK' if uname or host else 'FAIL'} username admin={'在' if uname else '不在'} hostname={'在' if host else '不在'}", flush=True)
except Exception as e:
    print(f"重启后登录 FAIL: {repr(e)[:300]}", flush=True)

M.api("DELETE", f"/projects/{pid}")
print("cleanup done", flush=True)

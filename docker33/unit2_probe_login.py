#!/usr/bin/env python3
"""单元 2（一个功能点）：重启后静默 console 上，回车探测登录能否建立 netmiko 会话？

流程：临时项目→节点→telnet 化→start→stop→start（复现静默场景）→等 20s→
ConnectHandler("gns3_xrd_telnet") → show version → 验证 IOS XR → 删项目。
只回答一个问题：gns3_xrd_telnet 通不通。
"""
import sys
import time

sys.path.insert(0, "/home/yueguobin/myCode/GNS3/gns3-api-mcp-test/docker33")
import matrix as M  # noqa: E402
import xrd_telnet  # noqa: E402,F401  (import 即注册 gns3_xrd_telnet)
from netmiko import ConnectHandler  # noqa: E402

st, tl = M.api("GET", "/templates")
tid = next(t["template_id"] for t in tl if t["name"] == "XRd Control Plane")
st, proj = M.api("POST", "/projects", {"name": f"unit2-probe-{time.strftime('%H%M%S')}", "auto_close": False})
pid = proj["project_id"]
st, node = M.api("POST", f"/projects/{pid}/templates/{tid}", {"x": 0, "y": 0})
nid, name = node["node_id"], node["name"]
M.api("PUT", f"/projects/{pid}/nodes/{nid}", {"console_type": "telnet"})
M.api("POST", f"/projects/{pid}/nodes/{nid}/start")
stn, n = M.api("GET", f"/projects/{pid}/nodes/{nid}")
port = n["console"]
print(f"setup: project={pid} port={port}", flush=True)
time.sleep(50)

M.api("POST", f"/projects/{pid}/nodes/{nid}/stop")
print("stopped", flush=True)
M.api("POST", f"/projects/{pid}/nodes/{nid}/start")
print("restarted，等 20s（复现静默窗口）...", flush=True)
time.sleep(20)

t0 = time.time()
try:
    conn = ConnectHandler(device_type="gns3_xrd_telnet", host="127.0.0.1", port=port,
                          username="admin", password="cisco", timeout=60)
    out = conn.send_command_timing("show version", delay_factor=2, read_timeout=60)
    conn.disconnect()
    ok = "IOS XR" in out
    print(f"UNIT2: {'PASS' if ok else 'FAIL'} 登录耗时={round(time.time()-t0,1)}s IOS XR={ok}", flush=True)
    print(out[:300], flush=True)
except Exception as e:
    print(f"UNIT2: FAIL 异常={repr(e)[:300]} 耗时={round(time.time()-t0,1)}s", flush=True)

M.api("DELETE", f"/projects/{pid}")
print("cleanup done", flush=True)

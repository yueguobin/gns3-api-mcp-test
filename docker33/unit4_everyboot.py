#!/usr/bin/env python3
"""单元 4（用户定策：直接改参数实测）：env 换 XR_EVERY_BOOT_CONFIG 全链小跑。

流程：建项目/节点 → 改参数（firstboot→everyboot，含 console_type telnet 化）→
首启登录 → commit hostname → 宿主侧 storage 快照 → stop → start →
再看：登录通否（对话框出没出）/ username admin 存亡 / hostname 存亡 / storage 内容。
"""
import os
import re
import sys
import time

sys.path.insert(0, "/home/yueguobin/myCode/GNS3/gns3-api-mcp-test/docker33")
import matrix as M  # noqa: E402
import xrd_telnet  # noqa: E402,F401  (注册 gns3_xrd_telnet：回车探测+登录/直通双分支)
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

def storage_dump(src, tag):
    print(f"  [{tag}] 宿主侧 {src}:", flush=True)
    if src and os.path.isdir(src):
        n = 0
        for root, dirs, files in os.walk(src):
            for f in files:
                p = os.path.join(root, f)
                if f != ".gns3_perms":
                    n += 1
        print(f"    非 perms 文件数: {n}", flush=True)
        rc, o = M.sh(["bash", "-c", f"grep -rl 'username' {src} 2>/dev/null | head -2"])
        print(f"    grep username: {o or '零命中'}", flush=True)
    else:
        print("    (不存在)", flush=True)

st, tl = M.api("GET", "/templates")
tid = next(t["template_id"] for t in tl if t["name"] == "XRd Control Plane")
st, proj = M.api("POST", "/projects", {"name": f"unit4-eb-{time.strftime('%H%M%S')}", "auto_close": False})
pid = proj["project_id"]
st, node = M.api("POST", f"/projects/{pid}/templates/{tid}", {"x": 0, "y": 0})
nid, name = node["node_id"], node["name"]

# 改参数：env 里 XR_FIRST_BOOT_CONFIG → XR_EVERY_BOOT_CONFIG（整属性替换：全量带回）
props = node.get("properties", {})
env = (props.get("environment") or "").replace("XR_FIRST_BOOT_CONFIG=", "XR_EVERY_BOOT_CONFIG=")
props["environment"] = env
st2, _ = M.api("PUT", f"/projects/{pid}/nodes/{nid}", {"properties": props})
st3, _ = M.api("PUT", f"/projects/{pid}/nodes/{nid}", {"console_type": "telnet"})
stn, n = M.api("GET", f"/projects/{pid}/nodes/{nid}")
env_now = (n.get("properties", {}).get("environment") or "")
print(f"setup: project={pid}", flush=True)
print(f"参数: PUT={st2}/{st3} env落地={'XR_EVERY_BOOT_CONFIG' in env_now} firstboot残留={'XR_FIRST_BOOT_CONFIG' in env_now} console={n.get('console_type')}", flush=True)

M.api("POST", f"/projects/{pid}/nodes/{nid}/start")
stn, n = M.api("GET", f"/projects/{pid}/nodes/{nid}")
port = n["console"]
print(f"start: port={port}，等 60s 首启...", flush=True)
time.sleep(60)

print("\n== 首启登录 ==", flush=True)
try:
    o = session(port, ["show version"])
    print(f"  登录={'OK' if 'IOS XR' in o else 'FAIL'} {o[:120]}", flush=True)
except Exception as e:
    print(f"  登录 FAIL: {repr(e)[:250]}", flush=True)

print("\n== commit hostname ==", flush=True)
try:
    o = session(port, ["configure", f"hostname {HOSTNAME}", "commit", "end"])
    print(f"  commit 输出尾: {o[-150:]}", flush=True)
    o = session(port, ["show running-config"])
    print(f"  show-run hostname={'在' if re.search(rf'^hostname {HOSTNAME}', o, re.M) else '不在'} username admin={'在' if re.search(r'^username admin', o, re.M) else '不在'}", flush=True)
except Exception as e:
    print(f"  FAIL: {repr(e)[:250]}", flush=True)

c = M.container_of(name, pid)
src = next((m["Source"] for m in M.mounts(c) if m.get("Destination") == "/xr-storage/config"), None)
print("\n== 首启后 storage 快照 ==", flush=True)
storage_dump(src, "首启后")

M.api("POST", f"/projects/{pid}/nodes/{nid}/stop")
M.api("POST", f"/projects/{pid}/nodes/{nid}/start")
print("\nrestarted，等 25s...", flush=True)
time.sleep(25)

print("== 重启后 ==", flush=True)
try:
    o = session(port, ["show running-config"])
    uname = re.search(r"^username admin", o, re.M)
    host = re.search(rf"^hostname {HOSTNAME}", o, re.M)
    print(f"  登录={'OK' if isinstance(o, str) and ('IOS XR' in o or 'hostname' in o or 'username' in o) else 'FAIL'}", flush=True)
    print(f"  username admin={'在' if uname else '不在'}  hostname {HOSTNAME}={'在' if host else '不在'}", flush=True)
    print(f"  输出尾: {o[-200:]}", flush=True)
except Exception as e:
    print(f"  登录 FAIL: {repr(e)[:400]}", flush=True)

print("\n== 重启后 storage 快照 ==", flush=True)
storage_dump(src, "重启后")

M.api("DELETE", f"/projects/{pid}")
print("cleanup done", flush=True)

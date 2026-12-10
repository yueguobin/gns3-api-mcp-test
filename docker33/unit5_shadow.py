#!/usr/bin/env python3
"""单元 5（一个功能点）：持久化卷改挂真根子目录 /xr-storage-shadow/{config,disk1}。

依据：镜像里 /xr-storage 全是符号链接（config/disk1/log/scratch → shadow/*）；
挂子目录会把符号链接遮成真实目录 → XRd 写 shadow 原层 → bind 收不到（单元 3 的
split-brain）。改挂 shadow 真根子目录：bind 不遮链接，/xr-storage/config →
shadow/config → 宿主 链路恢复；log 仍留镜像层（零持久化价值，12-08 已证）。

验证三点：重启后 ①无对话框（登录 OK）②hostname 存活 ③宿主侧收到文件。
"""
import os
import re
import sys
import time

sys.path.insert(0, "/home/yueguobin/myCode/GNS3/gns3-api-mcp-test/docker33")
import matrix as M  # noqa: E402
import xrd_telnet  # noqa: E402,F401
from netmiko import ConnectHandler  # noqa: E402

HOSTNAME = "xrd33"
NEW_EV = ["/xr-storage-shadow/config", "/xr-storage-shadow/disk1"]

def session(port, cmds):
    conn = ConnectHandler(device_type="gns3_xrd_telnet", host="127.0.0.1", port=port,
                          username="admin", password="cisco", timeout=60)
    outs = []
    for c in cmds:
        outs.append(f"%% {c}\n" + (conn.send_command_timing(c, delay_factor=3, max_loops=1200, read_timeout=90) or ""))
    conn.disconnect()
    return "\n".join(outs).replace("\r\n", "\n").replace("\r", "\n")

def storage_dump(c, tag):
    for dest in NEW_EV:
        src = next((m["Source"] for m in M.mounts(c) if m.get("Destination") == dest), None)
        if src and os.path.isdir(src):
            n = sum(len(fs) for _, _, fs in os.walk(src))
            rc, o = M.sh(["bash", "-c", f"grep -rl 'username\\|hostname' {src} 2>/dev/null | head -2"])
            print(f"  [{tag}] {dest} -> {src}: {n} 文件, grep username/hostname: {o or '零命中'}", flush=True)
        else:
            print(f"  [{tag}] {dest}: 未挂载/不存在", flush=True)

st, tl = M.api("GET", "/templates")
tid = next(t["template_id"] for t in tl if t["name"] == "XRd Control Plane")
st, proj = M.api("POST", "/projects", {"name": f"unit5-shadow-{time.strftime('%H%M%S')}", "auto_close": False})
pid = proj["project_id"]
st, node = M.api("POST", f"/projects/{pid}/templates/{tid}", {"x": 0, "y": 0})
nid, name = node["node_id"], node["name"]

# 改参数：extra_volumes → shadow 真根子目录（整属性替换：全量带回）
props = node.get("properties", {})
props["extra_volumes"] = NEW_EV
st2, _ = M.api("PUT", f"/projects/{pid}/nodes/{nid}", {"properties": props})
st3, _ = M.api("PUT", f"/projects/{pid}/nodes/{nid}", {"console_type": "telnet"})
stn, n = M.api("GET", f"/projects/{pid}/nodes/{nid}")
ev_now = n.get("properties", {}).get("extra_volumes", [])
print(f"setup: project={pid}", flush=True)
print(f"参数: PUT={st2}/{st3} extra_volumes落地={ev_now == NEW_EV} console={n.get('console_type')}", flush=True)

M.api("POST", f"/projects/{pid}/nodes/{nid}/start")
stn, n = M.api("GET", f"/projects/{pid}/nodes/{nid}")
port = n["console"]
print(f"start: port={port}，等 60s 首启...", flush=True)
time.sleep(60)
c = M.container_of(name, pid)
rc, o, _ = M.shell_probe(c, "ls -la /xr-storage/ 2>/dev/null | head -8")
print(f"容器侧 /xr-storage 链接状态: {o[:200]}", flush=True)
rc, o, _ = M.shell_probe(c, "grep xr-storage /proc/mounts 2>/dev/null")
print(f"容器侧 mounts: {o[:200] or '(无)'}", flush=True)

print("\n== 首启登录 + commit ==", flush=True)
try:
    o = session(port, ["show version"])
    print(f"  登录={'OK' if 'IOS XR' in o else 'FAIL'}", flush=True)
    o = session(port, ["configure", f"hostname {HOSTNAME}", "commit", "end"])
    o = session(port, ["show running-config"])
    print(f"  首启 show-run: hostname={'在' if re.search(rf'^hostname {HOSTNAME}', o, re.M) else '不在'} username admin={'在' if re.search(r'^username admin', o, re.M) else '不在'}", flush=True)
except Exception as e:
    print(f"  FAIL: {repr(e)[:300]}", flush=True)

print("\n== 首启后 storage ==", flush=True)
storage_dump(c, "首启后")

M.api("POST", f"/projects/{pid}/nodes/{nid}/stop")
M.api("POST", f"/projects/{pid}/nodes/{nid}/start")
print("\nrestarted，等 25s...", flush=True)
time.sleep(25)

print("== 重启后三验 ==", flush=True)
try:
    o = session(port, ["show running-config"])
    uname = re.search(r"^username admin", o, re.M)
    host = re.search(rf"^hostname {HOSTNAME}", o, re.M)
    prompt_host = re.search(r"RP/0/RP0/CPU0:(\S+)#", o)
    print(f"  ①登录={'OK' if uname or host else 'FAIL（可能对话框）'}", flush=True)
    print(f"  ②username admin={'在' if uname else '不在'}  ③hostname {HOSTNAME}={'在' if host else '不在'} (prompt={prompt_host.group(1) if prompt_host else '?'})", flush=True)
    print(f"  输出尾: {o[-150:]}", flush=True)
except Exception as e:
    print(f"  登录 FAIL: {repr(e)[:400]}", flush=True)

print("\n== 重启后 storage ==", flush=True)
storage_dump(c, "重启后")

M.api("DELETE", f"/projects/{pid}")
print("cleanup done", flush=True)

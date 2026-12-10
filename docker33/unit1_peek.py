#!/usr/bin/env python3
"""单元 1（一次只测一个功能点）：plain-restart 后 console 上到底是什么？

流程：临时项目→节点→telnet 化→start→stop(同步)→start→裸窥 console 25s→删项目。
不做 netmiko、不 commit、不 close——只回答一个问题：重启后 tty 输出什么。
"""
import re
import socket
import sys
import time

sys.path.insert(0, "/home/yueguobin/myCode/GNS3/gns3-api-mcp-test/docker33")
import matrix as M  # noqa: E402

st, tl = M.api("GET", "/templates")
tid = next(t["template_id"] for t in tl if t["name"] == "XRd Control Plane")
st, proj = M.api("POST", "/projects", {"name": f"unit1-peek-{time.strftime('%H%M%S')}", "auto_close": False})
pid = proj["project_id"]
st, node = M.api("POST", f"/projects/{pid}/templates/{tid}", {"x": 0, "y": 0})
nid, name = node["node_id"], node["name"]
M.api("PUT", f"/projects/{pid}/nodes/{nid}", {"console_type": "telnet"})
st, _ = M.api("POST", f"/projects/{pid}/nodes/{nid}/start")
stn, n = M.api("GET", f"/projects/{pid}/nodes/{nid}")
port = n["console"]
print(f"setup: project={pid} port={port} start={st}", flush=True)
time.sleep(50)   # 首启稳住（实测 <60s 出 banner）

def peek(port, sec):
    s = socket.create_connection(("127.0.0.1", port), timeout=5)
    s.settimeout(2.0)
    buf = b""
    end = time.time() + sec
    while time.time() < end:
        try:
            d = s.recv(4096)
            if not d:
                break
            buf += d
        except socket.timeout:
            continue
        except OSError:
            break
    s.close()
    t = buf.decode(errors="replace")
    return re.sub(r"\x1b\[[0-9;?]*[a-zA-Z]", "", t).replace("\r\n", "\n").replace("\r", "\n")

t1 = peek(port, 10)
print(f"首启后窥 10s: banner={'User Access' in t1} bytes={len(t1)}", flush=True)

st, _ = M.api("POST", f"/projects/{pid}/nodes/{nid}/stop")
print(f"stop={st}", flush=True)

st, _ = M.api("POST", f"/projects/{pid}/nodes/{nid}/start")
print(f"restart={st}，等 20s 后裸窥 25s...", flush=True)
time.sleep(20)
t2 = peek(port, 25)
print("=" * 40, "重启后 console 原文（尾 1200 字）", "=" * 40, flush=True)
print(t2[-1200:] if t2 else "(空——25 秒内 console 无任何输出)", flush=True)
print("=" * 90, flush=True)
print(f"判定: banner={'User Access' in t2} bytes={len(t2)}", flush=True)

M.api("DELETE", f"/projects/{pid}")
print("cleanup done", flush=True)

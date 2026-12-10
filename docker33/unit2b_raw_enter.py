#!/usr/bin/env python3
"""单元 2b（同一功能点的裸形态）：重启后 console 对回车到底有没有反应？

裸 socket：连上 → 逐次发 b"\\n" → 每次 read 2s → 打印每次响应的原始可读文本。
不看 netmiko、不套模式——只回答：回车戳下去，tty 吐不吐东西、吐的是什么。
"""
import re
import socket
import sys
import time

sys.path.insert(0, "/home/yueguobin/myCode/GNS3/gns3-api-mcp-test/docker33")
import matrix as M  # noqa: E402

st, tl = M.api("GET", "/templates")
tid = next(t["template_id"] for t in tl if t["name"] == "XRd Control Plane")
st, proj = M.api("POST", "/projects", {"name": f"unit2b-raw-{time.strftime('%H%M%S')}", "auto_close": False})
pid = proj["project_id"]
st, node = M.api("POST", f"/projects/{pid}/templates/{tid}", {"x": 0, "y": 0})
nid, name = node["node_id"], node["name"]
M.api("PUT", f"/projects/{pid}/nodes/{nid}", {"console_type": "telnet"})
M.api("POST", f"/projects/{pid}/nodes/{nid}/start")
stn, n = M.api("GET", f"/projects/{pid}/nodes/{nid}")
port = n["console"]
print(f"setup: port={port}", flush=True)
time.sleep(50)

M.api("POST", f"/projects/{pid}/nodes/{nid}/stop")
M.api("POST", f"/projects/{pid}/nodes/{nid}/start")
print("restarted，等 20s...", flush=True)
time.sleep(20)

def readable(b):
    t = b.decode(errors="replace")
    return re.sub(r"\x1b\[[0-9;?]*[a-zA-Z]", "", t).replace("\r\n", "\n").replace("\r", "\n")

s = socket.create_connection(("127.0.0.1", port), timeout=5)
s.settimeout(2.0)
for i in range(6):
    s.send(b"\n")
    time.sleep(0.5)
    got = b""
    end = time.time() + 2
    while time.time() < end:
        try:
            d = s.recv(4096)
            if not d:
                got += b"(EOF)"
                break
            got += d
        except socket.timeout:
            break
    txt = readable(got)
    print(f"--- enter#{i+1}: {len(got)}B -> {txt!r}", flush=True)
s.close()

M.api("DELETE", f"/projects/{pid}")
print("cleanup done", flush=True)

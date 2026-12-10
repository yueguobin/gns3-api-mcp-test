#!/usr/bin/env python3
"""单元 3（一个功能点）：首启后，/xr-storage/config 里到底存没存东西？

只回答一个问题：种子（或任何配置）是否落进了 xr-storage。
宿主侧 ls + find + 内容 grep，另外容器侧 exec 对照。
"""
import os
import sys
import time

sys.path.insert(0, "/home/yueguobin/myCode/GNS3/gns3-api-mcp-test/docker33")
import matrix as M  # noqa: E402

st, tl = M.api("GET", "/templates")
tid = next(t["template_id"] for t in tl if t["name"] == "XRd Control Plane")
st, proj = M.api("POST", "/projects", {"name": f"unit3-store-{time.strftime('%H%M%S')}", "auto_close": False})
pid = proj["project_id"]
st, node = M.api("POST", f"/projects/{pid}/templates/{tid}", {"x": 0, "y": 0})
nid, name = node["node_id"], node["name"]
M.api("PUT", f"/projects/{pid}/nodes/{nid}", {"console_type": "telnet"})
M.api("POST", f"/projects/{pid}/nodes/{nid}/start")
print(f"setup: project={pid} node={nid}", flush=True)
time.sleep(75)   # 首启稳住（首启后 login 可用约 50s）

c = M.container_of(name, pid)
src = next((m["Source"] for m in M.mounts(c) if m.get("Destination") == "/xr-storage/config"), None)
print(f"container={c} host_source={src}", flush=True)

print("\n== 宿主侧 /xr-storage/config ==")
if src and os.path.isdir(src):
    for root, dirs, files in os.walk(src):
        rel = os.path.relpath(root, src)
        for f in files:
            p = os.path.join(root, f)
            print(f"  {os.path.join(rel, f) if rel != '.' else f}  ({os.path.getsize(p)}B)", flush=True)
        if not dirs and not files and rel == ".":
            print("  (空目录)", flush=True)
    rc, out = M.sh(["grep", "-rl", "username", src])
    print(f"grep username: {out or '(零命中)'}", flush=True)
    rc, out = M.sh(["grep -rl 'hostname' " + src + " 2>/dev/null || true"], timeout=30)
    rc2, out2 = M.sh(["bash", "-c", f"grep -rl 'hostname' {src} 2>/dev/null | head -3"])
    print(f"grep hostname: {out2 or '(零命中)'}", flush=True)
else:
    print(f"  (宿主目录不存在或未挂载: {src})", flush=True)

print("\n== 容器侧对照 ==")
rc, o, mode = M.shell_probe(c, "ls -la /xr-storage/config 2>/dev/null | head -20")
print(o, flush=True)

M.api("DELETE", f"/projects/{pid}")
print("\ncleanup done", flush=True)

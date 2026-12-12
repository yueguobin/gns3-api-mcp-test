#!/usr/bin/env python3
"""skip_init + extra_hosts 修复聚焦复测（gns3-server cd5f551d0，12-11 落地）。

修复机制（vendor_docker_vm.py _skip_init_hosts_content）：NetworkDisabled 容器
Docker 不生成 /etc/hosts（buildah 镜像空文件，localhost 都不解析，init.sh 又被
SKIP_INIT 跳过=GNS3_EXTRA_HOSTS env 死信）——现在 server 在声明了 extra_hosts
的 skip_init 容器上代写 init.sh 风格 hosts 行 + extra 条目
（# GNS3_EXTRA_HOSTS_START/END 包裹），bind 到 /etc/hosts。

XRd / SRLinux / cJunosEvolved 三个 SKIP_INIT 模板逐个：建节点（merged 四参数
含 extra_hosts）→ start → 三面断言：
  面1 挂载：/etc/hosts bind 存在
  面2 容器内：advhost33.local 条目 + START marker + localhost 行
  面3 宿主侧：{working_dir}/hosts 源文件同内容
env GNS3_EXTRA_HOSTS / HostConfig 作旁证记录（不参与断言）。

测试项1 XRd  / 测试项2 SRLinux / 测试项3 cJunosEvolved / 测试项4 环境还原复核。
跑完项目/节点自删。
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import matrix as M  # noqa: E402

NOS = ["XRd Control Plane", "SRLinux", "cJunosEvolved"]

checks = []
def chk(ref, desc, ok, got=""):
    checks.append({"ref": ref, "check": desc, "ok": bool(ok), "got": str(got)[:250]})
    print(f"[H ] {'PASS' if ok else 'FAIL'}  {ref}  {desc}" + ("" if ok else f"  got: {str(got)[:180]}"), flush=True)
    return ok


def hosts_face_checks(c, nos_tag):
    """三面断言：bind 挂载 / 容器内内容 / 宿主侧源文件。返回 (all_ok, got)。"""
    got = {}
    mounts = M.mounts(c)
    entry = next((m for m in mounts if m.get("Destination") == "/etc/hosts"), None)
    got["bind"] = "ok" if entry else "NO-BIND"
    src = (entry or {}).get("Source")
    rc, o, _ = M.shell_probe(c, "cat /etc/hosts 2>/dev/null || echo NO-FILE")
    inside = o
    got["inside"] = ("ok" if ("advhost33.local" in inside and "# GNS3_EXTRA_HOSTS_START" in inside
                              and "localhost" in inside) else f"fail({inside[:90]!r})")
    if src:
        rc2, o2 = M.sh(["cat", src])
        got["hostside"] = "ok" if ("advhost33.local" in o2 and "# GNS3_EXTRA_HOSTS_START" in o2) else f"fail({o2[:90]!r})"
    else:
        got["hostside"] = "fail(no source)"
    # 旁证（不判）
    rc3, o3, _ = M.shell_probe(c, "printenv GNS3_EXTRA_HOSTS || echo MISSING")
    rc4, o4 = M.sh(["docker", "inspect", "-f", "{{json .HostConfig.ExtraHosts}}", c])
    print(f"  [{nos_tag}] 旁证: env={o3[:60]!r} HostConfig={o4[:40]!r}", flush=True)
    ok = all(str(v).startswith("ok") for v in got.values())
    return ok, got


def probe_one(tpl_name):
    ref = f"测试项{idx}"
    st, tl = M.api("GET", "/templates")
    tpl = next((t for t in tl if t["name"] == tpl_name), None)
    if not tpl:
        return chk(ref, f"{tpl_name}: 模板缺失", False, "template not found")
    pid = None
    try:
        st, proj = M.api("POST", "/projects", {"name": f"matrix33-xhost-{tpl_name.split()[0].lower()}-{time.strftime('%H%M%S')}", "auto_close": False})
        pid = proj.get("project_id") if isinstance(proj, dict) else None
        if st != 201 or not pid:
            return chk(ref, f"{tpl_name}: 建项目失败", False, f"{st} {str(proj)[:120]}")
        st, node = M.api("POST", f"/projects/{pid}/templates/{tpl['template_id']}", {"x": 0, "y": 0})
        nid, name = node.get("node_id"), node.get("name")
        props = M.merged(tpl)   # extra_hosts 至少含 TEST_HOST（模板基线不顶掉）
        style, ok_put, note = M.put_node_props(pid, nid, props)
        if not ok_put:
            return chk(ref, f"{tpl_name}: 四参数 PUT 未落位", False, note or "verify failed")
        st, body = M.api("POST", f"/projects/{pid}/nodes/{nid}/start")
        if st not in (200, 201):
            return chk(ref, f"{tpl_name}: start 失败", False, f"{st} {str(body)[:150]}")
        c = M.container_of(name, pid)
        w = M.watch_container(c, 20)
        if not w["alive"]:
            return chk(ref, f"{tpl_name}: 容器未存活", False, str(w)[:150])
        ok, got = hosts_face_checks(c, tpl_name)
        return chk(ref, f"{tpl_name} skip_init+extra_hosts 三面断言 {got}", ok, str(got))
    except Exception as e:
        return chk(ref, f"{tpl_name}: harness 异常", False, repr(e)[:180])
    finally:
        if pid:
            try:
                st, nodes_now = M.api("GET", f"/projects/{pid}/nodes")
                nl = nodes_now.get("nodes") if isinstance(nodes_now, dict) else (nodes_now or [])
                for n in nl:
                    if n.get("status") == "started":
                        M.api("POST", f"/projects/{pid}/nodes/{n['node_id']}/stop")
                end = time.time() + 90
                while time.time() < end:
                    states = [M.inspect_state(M.container_of(n.get("name"), pid)) for n in nl]
                    if all(s is None or s["status"] == "exited" for s in states):
                        break
                    time.sleep(3)
                M.api("DELETE", f"/projects/{pid}")
            except Exception as e:
                print(f"  cleanup warn: {repr(e)[:120]}", flush=True)


if __name__ == "__main__":
    run_id = time.strftime("%Y%m%d-%H%M%S")
    outdir = os.path.join(M.WORKDIR, "out", f"run-{run_id}-xhost")
    os.makedirs(outdir, exist_ok=True)
    log = open(os.path.join(outdir, "run.log"), "w")
    class Tee:
        def write(self, s):
            sys.__stdout__.write(s); log.write(s)
        def flush(self):
            sys.__stdout__.flush(); log.flush()
    sys.stdout = Tee()

    st, ver = M.api("GET", "/version")
    print(f"server: {ver.get('version', '?')} (http {st})", flush=True)
    rc, outv0 = M.sh(["docker", "volume", "ls", "-q"])
    vol_before = set(outv0.split())

    idx = 0
    for tpl_name in NOS:
        idx += 1
        print("=" * 72, flush=True)
        probe_one(tpl_name)

    # 测试项4 环境还原复核：docker 卷增量 + 孤儿容器
    print("=" * 72, flush=True)
    time.sleep(6)
    rc, outv = M.sh(["docker", "volume", "ls", "-q"])
    new_vols = sorted(set(outv.split()) - vol_before)
    rc, outc = M.sh(["docker", "ps", "-a", "--format", "{{.Names}}"])
    st, pl = M.api("GET", "/projects")
    live = {p_["project_id"] for p_ in pl or []}
    xhost_left = [l for l in outc.splitlines() if "matrix33-xhost" in l]
    chk("测试项4", f"环境还原：卷增量零 + xhost 容器零 {new_vols or ''}",
        not new_vols and not xhost_left, f"vols={new_vols} containers={xhost_left}")

    fails = [c_ for c_ in checks if not c_["ok"]]
    print(f"\n{'='*60}", flush=True)
    print(f"skip_init extra_hosts verdict: {'ALL-GREEN' if not fails else f'{len(fails)} FAIL'} / {len(checks)} checks", flush=True)
    for f_ in fails:
        print(f"  FAIL {f_['ref']}: {f_['check']}  got: {f_['got'][:160]}", flush=True)
    with open(os.path.join(outdir, "state.json"), "w") as f:
        json.dump(checks, f, indent=1, ensure_ascii=False)
    print(f"artifacts: {outdir}", flush=True)
    sys.exit(0 if not fails else 1)

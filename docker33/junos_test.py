#!/usr/bin/env python3
"""cJunosEvolved 单独复测（docker33 补充口径，按 XRd/SRLinux X01–X15 样子）。

matrix.py EXCLUDED 排除 cJunosEvolved（KVM-in-container NOS 不进通用 roster）；
本脚本按 3.1.0a8 当前口径单跑全链：四参数 PUT + Junos 配置 commit 持久化 +
plain-restart/关开环两环 + 六面残留审计 + 全服孤儿扫描。复用 matrix.py 成熟件。

CLI 通道定案（12-11/12 轮，gns3_junos_telnet 自研驱动，测试仓库先行）：
- console_type 保持模板原生 docker_exec，禁止任何手术；netmiko 不管
  console_type，docker_exec console 同样以 TCP telnet 语义服务在 console 端口；
- 两阶段 console：首启 bootstrap 免登录直达 root@re0>；任一会话退出后转
  FreeBSD getty，getty 静默拒 root（securetty），必须 admin/admin@123 ——
  驱动 telnet_login 状态机自适配（bootstrap/getty/mgd 冷启动窗口）；
- commit 回显竞态已由驱动 commit() 覆盖（loop-read 等 "commit complete"，
  docker_exec 共享慢 console 上单次 expect 会抢跑）；
- 模式纪律：operational 命令只在 operational 提示符下敲（每次配置流后
  ensure_operational），正控锚 `show configuration system host-name` 的
  `host-name junos33;`（回显锚，历史轮 T3 假阳性教训）。

持久化模型（模板 usage 白纸黑字 + 本轮实证）：
- /home/evo（VM 磁盘）与 /root/.ssh 在 stop/start 与容器重建（close/open）
  后都存活 → X09 hostname 持久按断言跑；
- stop 是优雅 SIGTERM（最长 ~3.5 min）→ stop 轮询窗口放宽到 300s；
- 运行态 DELETE = 强杀容器，近期写入可能丢（模板明示，X10 只断言 204+摘除）。

首启口径：boot 消息立即可见，CLI 应答 show version 即 ready（mgd 冷启动
"System is not yet ready" 窗口由驱动轮询消化）；嵌套 KVM 首启上限 10 分钟。
"""
import glob
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import matrix as M  # noqa: E402
import junos_telnet  # noqa: E402,F401  # 导入即注册 gns3_junos_telnet

from netmiko import ConnectHandler  # noqa: E402

TPL_NAME = "cJunosEvolved"
FIRST_BOOT_MAX = 600   # 嵌套 KVM 首启上限 10 分钟
WARM_BOOT_MAX = 480    # 温启动（VM 磁盘已持久化）
STOP_MAX = 300         # 模板口径优雅 SIGTERM 最长 ~3.5 分钟，轮询放宽到 300s
HOSTNAME = "junos33"
JUSER = "admin"        # getty 拒 root（securetty 静默无 Password 提示），admin 是 super-user
JPASS = "admin@123"

checks = []
def chk(ref, desc, ok, got=""):
    checks.append({"ref": ref, "check": desc, "ok": bool(ok), "got": str(got)[:250]})
    print(f"[X ] {'PASS' if ok else 'FAIL'}  {ref}  {desc}" + ("" if ok else f"  got: {str(got)[:180]}"), flush=True)
    return ok

def obs(ref, desc, got):
    checks.append({"ref": ref, "check": desc, "ok": True, "obs": str(got)[:250]})
    print(f"[X ] OBS   {ref}  {desc}  got: {str(got)[:160]}", flush=True)

# ------------------------------------------------------------- Junos probes
def _norm(out):
    return (out or "").replace("\r\n", "\n").replace("\r", "\n")

def _connect(port):
    return ConnectHandler(device_type="gns3_junos_telnet", host="127.0.0.1", port=port,
                          username=JUSER, password=JPASS,
                          global_delay_factor=2, timeout=90)

def _ensure_operational(conn):
    """共享 console 绝不留在 [edit]：check_config_mode 在 mgd 忙时会 ReadTimeout，
    失败也走 timing 式 'exit configuration-mode' 兜底并重试（历史轮定案）。"""
    for _ in range(3):
        try:
            if not conn.check_config_mode():
                return True
        except Exception:
            pass
        try:
            conn.send_command_timing("exit configuration-mode", read_timeout=45)
        except Exception:
            pass
        time.sleep(2)
    return False

def junos_show(port, cmds, timeout=90):
    """netmiko gns3_junos_telnet 单会话 operational 命令：登录→逐条
    send_command_timing→断开。返回 (rc, 归一化全部输出)。"""
    try:
        conn = _connect(port)
    except Exception as e:
        return 1, repr(e)[:200]
    outs = []
    try:
        _ensure_operational(conn)
        for cmd in cmds:
            o = conn.send_command_timing(cmd, delay_factor=3, max_loops=1500, read_timeout=timeout)
            outs.append(f"%% {cmd}\n{o or ''}")
    finally:
        try:
            conn.disconnect()
        except Exception:
            pass
    return 0, _norm("\n".join(outs))

def junos_config(port, cfg_lines, timeout=240):
    """单会话配置流：configure→cfg→commit(驱动 loop-read 防回显竞态)→
    必退 operational。commit 被拒自动 rollback。返回 (0 ok/2 rejected, 输出)。"""
    try:
        conn = _connect(port)
    except Exception as e:
        return 1, repr(e)[:200]
    outs = []
    ok = False
    try:
        out = conn.send_config_set(cfg_lines, exit_config_mode=False)
        outs.append(f"%% configure\n{out}")
        try:
            commit_out = conn.commit(read_timeout=timeout)
            outs.append(f"%% commit\n{commit_out}")
            ok = "commit complete" in commit_out
        except ValueError as e:
            outs.append(f"%% commit REJECTED\n{e}")
            conn.send_command_timing("rollback", read_timeout=30)
        _ensure_operational(conn)
    finally:
        try:
            conn.disconnect()
        except Exception:
            pass
    return (0 if ok else 2), _norm("\n".join(outs))

def junos_ready(port, c, max_s):
    """轮询直到 Junos 控制面应答 show version（容器必须全程 running）。"""
    end = time.time() + max_s
    t0 = time.time()
    last = ""
    while time.time() < end:
        s = M.inspect_state(c)
        if s is None or s["status"] != "running":
            return {"ready": False, "why": f"container not running: {s}", "secs": round(time.time() - t0)}
        rc, out = junos_show(port, ["show version"], timeout=90)
        last = out
        if re.search(r"Junos", out, re.I) and "junos_show" not in out:
            banner = next((l for l in out.splitlines() if re.search(r"Junos", l, re.I)), "")[:90]
            return {"ready": True, "secs": round(time.time() - t0), "banner": banner}
        time.sleep(20)
    return {"ready": False, "why": "timeout", "secs": round(time.time() - t0), "tail": last[-300:]}

def params_checks(c):
    """四参数容器内功能核查（KVM 镜像 bash 全可用，shell_probe 带兜底）。"""
    ck = {}
    rc, o, _ = M.shell_probe(c, "printenv ADVTEST_ENV || echo MISSING")
    ck["env"] = "ok" if "matrix33" in o else f"fail({o[:50]})"
    rc, o, _ = M.shell_probe(c, f"cat {M.TEST_CFG_TARGET} 2>/dev/null || echo MISSING")
    ck["extra_configs"] = "ok" if "advtest-matrix33" in o else f"fail({o[:50]})"
    rc, o, _ = M.shell_probe(c, f"echo {M.MARKER} > {M.TEST_EV}/marker.txt && cat {M.TEST_EV}/marker.txt")
    ck["extra_volumes"] = "ok" if M.MARKER in o else f"fail({o[:50]})"
    return ck

def params_hostside(c):
    ck = {}
    src = next((m["Source"] for m in M.mounts(c) if m.get("Destination") == M.TEST_EV), None)
    if src:
        rc, o = M.sh(["cat", f"{src}/marker.txt"])
        ck["ev_host"] = "ok" if M.MARKER in o else f"fail({o[:50]})"
    src2 = next((m["Source"] for m in M.mounts(c) if m.get("Destination") == M.TEST_CFG_TARGET), None)
    if src2:
        rc, o = M.sh(["cat", src2])
        ck["cfg_host"] = "ok" if "advtest-matrix33" in o else f"fail({o[:50]})"
    ck["tpl_volumes_mounted"] = sorted(m["Destination"] for m in M.mounts(c)
                                       if m.get("Destination") in set(tpl_extra_volumes))
    return ck

def wait_node_stopped(c, max_s=STOP_MAX):
    """stop 是优雅 SIGTERM（模板口径最长 ~3.5 min）：轮询容器 exited 驻留。"""
    end = time.time() + max_s
    while time.time() < end:
        s = M.inspect_state(c)
        if s and s["status"] == "exited":
            return s
        time.sleep(3)
    return None

# ---------------------------------------------------------------- main flow
def main():
    run_id = time.strftime("%Y%m%d-%H%M%S")
    outdir = os.path.join(M.WORKDIR, "out", f"run-{run_id}-junos-full")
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
    st, tl = M.api("GET", "/templates")
    tpl = next((t for t in tl if t["name"] == TPL_NAME), None)
    if not tpl:
        print(f"FATAL: template '{TPL_NAME}' not found"); return 1
    global tpl_extra_volumes
    tpl_extra_volumes = tpl.get("extra_volumes") or []
    tid = tpl["template_id"]
    print(f"template: {TPL_NAME} = {tid}  image={tpl.get('image')}", flush=True)

    rc, outv0 = M.sh(["docker", "volume", "ls", "-q"])
    vol_before = set(outv0.split())

    pid = None
    try:
        # X01 project
        st, proj = M.api("POST", "/projects", {"name": f"matrix33-junos-{time.strftime('%H%M%S')}", "auto_close": False})
        pid = proj.get("project_id") if isinstance(proj, dict) else None
        chk("X01", "POST /projects -> 201 opened", st == 201 and bool(pid) and proj.get("status") == "opened", f"{st} {str(proj)[:140]}")

        # X02 node（console_type 保持模板原生 docker_exec，禁止手术）
        st, node = M.api("POST", f"/projects/{pid}/templates/{tid}", {"x": 0, "y": 0})
        nid, name = node.get("node_id"), node.get("name")
        st4, node4 = M.api("GET", f"/projects/{pid}/nodes/{nid}")
        ct = node4.get("console_type") if st4 == 200 else "?"
        chk("X02", f"create node -> 201 stopped + console_type 原样({ct})",
            st == 201 and bool(nid) and node.get("status") == "stopped" and ct == tpl.get("console_type"),
            f"{st} {str(node)[:120]}")

        # X03 四参数合并 PUT（模板基线不顶掉——整属性替换教训）
        props = M.merged(tpl)
        style, ok, note = M.put_node_props(pid, nid, props)
        chk("X03", f"四参数 PUT 落位 ({style})", ok, note or "verify failed")

        # X04 首启 + Junos ready（netmiko 探针，console 端口取自节点 GET）
        t0 = time.time()
        st, body = M.api("POST", f"/projects/{pid}/nodes/{nid}/start")
        port = None
        for _ in range(10):
            stn, n = M.api("GET", f"/projects/{pid}/nodes/{nid}")
            if stn == 200 and n.get("console"):
                port = n["console"]; break
            time.sleep(2)
        c = M.container_of(name, pid)
        r = junos_ready(port, c, FIRST_BOOT_MAX) if st in (200, 201) and c and port else {"ready": False, "why": f"start {st} c={c} port={port}"}
        chk("X04", f"首启 Junos ready ({r.get('secs','?')}s, {r.get('banner','')[:60]})", r["ready"], r.get("why") or r.get("tail", ""))

        # X05 四参数功能核查（容器内 + 宿主侧）
        ck = params_checks(c)
        hk = params_hostside(c)
        ck.update({k: v for k, v in hk.items() if k != "tpl_volumes_mounted"})
        chk("X05", f"四参数容器内+宿主侧核查 {ck}", all(str(v).startswith("ok") for v in ck.values()), str(ck))

        # X05b extra_hosts（12-11 server 修复 cd5f551d0 起升级为断言）：skip_init
        # 容器的 /etc/hosts 由 server 代写并 bind（NetworkDisabled 下 Docker 不
        # 生成该文件，本镜像 buildah 空文件）——非镜像原生行为；env
        # GNS3_EXTRA_HOSTS 在 skip_init 下仍是死信（init.sh 跳过），权威机制=bind
        hb = next((m for m in M.mounts(c) if m.get("Destination") == "/etc/hosts"), None)
        rc, o, _ = M.shell_probe(c, "cat /etc/hosts 2>/dev/null || echo NO-FILE")
        inside_ok = ("advhost33.local" in o and "# GNS3_EXTRA_HOSTS_START" in o and "localhost" in o)
        hsrc = (hb or {}).get("Source")
        rc2, o2 = M.sh(["cat", hsrc]) if hsrc else (1, "")
        src_ok = bool(hsrc) and "advhost33.local" in o2 and "# GNS3_EXTRA_HOSTS_START" in o2
        rc, ohc = M.sh(["docker", "inspect", "-f", "{{json .HostConfig.ExtraHosts}}", c])
        chk("X05b", f"extra_hosts skip_init 三面生效 bind={bool(hb)} inside={inside_ok} hostside={src_ok}（HostConfig={ohc[:40]} 恒 null=旁证）",
            bool(hb) and inside_ok and src_ok,
            f"inside={o[:100]!r} src={o2[:100]!r}")
        # 特权与 perms 旁证
        rc, o = M.sh(["docker", "inspect", "-f", "{{.HostConfig.Privileged}}", c])
        obs("X05c", f"容器 Privileged={o}（KVM-in-container 必真）", "")
        hits = [m["Destination"] for m in M.mounts(c)
                if m.get("Source") and "/hostvol" in (M.sh(["cat", f"{m['Source']}/.gns3_perms"])[1] or "")]
        obs("X05d", f".gns3_perms /hostvol 前缀扫描: {hits or '零命中'}", "")
        # 持久化模型旁证（模板 usage: /home/evo=VM 磁盘 bind，重建存活）
        mdests = sorted(m.get("Destination", "") for m in M.mounts(c))
        rc, o, _ = M.shell_probe(c, "ls /config 2>/dev/null | head -5; echo ---; ls /home/evo 2>/dev/null | head -5")
        obs("X05e", f"挂载面={mdests} /config,/home/evo 内容: {o[:120]!r}", "")

        # X06 Junos 配置提交 + 正控（commit 正控 = "commit complete"，
        # 配置正控 = show configuration 锚 host-name junos33;）
        rc, out = junos_config(port, [f"set system host-name {HOSTNAME}"], timeout=240)
        rc2, out2 = junos_show(port, ["show configuration system host-name"], timeout=120)
        committed = bool(re.search(rf"^host-name {HOSTNAME};\s*$", out2, re.M))
        chk("X06", f"configure/commit/show-configuration 定案 hostname={HOSTNAME}",
            rc == 0 and committed, f"cfg_rc={rc} commit_tail={out[-200:]} show={out2[-200:]}")

        # X07 运行态 PUT extra_configs -> 409
        st, body = M.api("PUT", f"/projects/{pid}/nodes/{nid}", {"properties": {"extra_configs": [{"target": "/etc/e9.txt", "content": "x"}]}})
        chk("X07", "运行态 extra_configs PUT -> 409 compute_conflict",
            st == 409 and isinstance(body, dict) and body.get("code") == "compute_conflict", f"{st} {str(body)[:160]}")

        # X08 plain-restart：优雅 stop（SIGTERM 最长 3.5min）→驻留 exited→start→
        # Junos ready + hostname 持久（VM 磁盘在同一容器内）
        st, body = M.api("POST", f"/projects/{pid}/nodes/{nid}/stop")
        stopped = wait_node_stopped(c)
        exit_code = (stopped or {}).get("exit")
        st2, body2 = M.api("POST", f"/projects/{pid}/nodes/{nid}/start")
        r = junos_ready(port, c, WARM_BOOT_MAX) if st2 in (200, 201) else {"ready": False, "why": f"restart {st2}"}
        rc3, out3 = junos_show(port, ["show configuration system host-name"], timeout=120)
        persist = bool(re.search(rf"^host-name {HOSTNAME};\s*$", out3, re.M))
        chk("X08", f"plain-restart Junos ready+hostname 持久 (stop exit={exit_code}, 驻留={stopped is not None}, {r.get('secs','?')}s)",
            st == 200 and stopped is not None and r["ready"] and persist,
            (r.get("why", "") + (f" tail={r.get('tail','')[:200]}" if r.get("tail") else "") + f" persist={persist} show={out3[-120:]}").strip())
        ck = params_checks(c)
        chk("X08b", f"plain-restart 后参数持久 {ck}", all(str(v).startswith("ok") for v in ck.values()), str(ck))

        # X09 关开环（状态门控版）：显式优雅 stop（刷盘刚需——close 内部 stop 走
        # 立即 kill 分支，跳过优雅关机=VM 磁盘不刷盘）→ close 等 project=closed
        # 且容器 destroy → open 等 opened 且容器重建 → start。模板明示 /home/evo
        # (VM 磁盘) 重建存活 → hostname 持久按断言跑。
        def wait_project(want, max_s=60):
            end = time.time() + max_s
            while time.time() < end:
                stp, p = M.api("GET", f"/projects/{pid}")
                if stp == 200 and p.get("status") == want:
                    return True
                time.sleep(2)
            return False
        st_stop, _ = M.api("POST", f"/projects/{pid}/nodes/{nid}/stop")
        ok_stop = wait_node_stopped(c) is not None
        stn, nn = M.api("GET", f"/projects/{pid}/nodes/{nid}")
        ok_stop = ok_stop and nn.get("status") == "stopped"
        st_close, _ = M.api("POST", f"/projects/{pid}/close")
        ok_closed = wait_project("closed")
        ok_gone = False
        end = time.time() + 60
        while time.time() < end:
            if M.container_of(name, pid) is None:
                ok_gone = True; break
            time.sleep(2)
        time.sleep(4)
        st_open, _ = M.api("POST", f"/projects/{pid}/open")
        ok_opened = wait_project("opened")
        ok_back = False
        end = time.time() + 60
        while time.time() < end:
            if M.container_of(name, pid) is not None:
                ok_back = True; break
            time.sleep(2)
        time.sleep(4)
        st_start, _ = M.api("POST", f"/projects/{pid}/nodes/{nid}/start")
        stn, nn = M.api("GET", f"/projects/{pid}/nodes/{nid}")
        port = nn.get("console") or port   # 重建后刷新 console 端口（防御性刷新）
        r = junos_ready(port, c, WARM_BOOT_MAX) if st_start in (200, 201) else {"ready": False, "why": f"start {st_start}"}
        rc4, out4 = junos_show(port, ["show configuration system host-name"], timeout=120)
        persist = bool(re.search(rf"^host-name {HOSTNAME};\s*$", out4, re.M))
        ck = params_checks(c)
        mounts_ok = {m["Destination"] for m in M.mounts(c)} >= (set(tpl_extra_volumes) | {M.TEST_EV, M.TEST_CFG_TARGET})
        gates = f"stop={ok_stop} closed={ok_closed}/{st_close} gone={ok_gone} opened={ok_opened}/{st_open} back={ok_back} start={st_start}"
        fail_bits = r.get("why", "")
        if r.get("tail"):
            fail_bits += f" tail={r['tail'][:150]}"
        fail_bits = (fail_bits + f" {gates} persist={persist} mounts_ok={mounts_ok} {str(ck)[:80]}").strip()
        chk("X09", f"关开环(状态门控) Junos ready+hostname+参数+挂载全持久 ({gates}, {r.get('secs','?')}s)",
            ok_stop and ok_closed and ok_gone and ok_opened and ok_back and st_start in (200, 201)
            and r["ready"] and persist and mounts_ok and all(str(v).startswith("ok") for v in ck.values()),
            fail_bits)

        # X10 运行态删节点（模板明示强杀：只断言 204+摘除，不断言近期写入）
        st, body = M.api("DELETE", f"/projects/{pid}/nodes/{nid}")
        gone = False
        for _ in range(15):
            if M.inspect_state(c) is None:
                gone = True; break
            time.sleep(4)
        base = M._projects_base(c) if c else None
        d = f"{base}/{pid}/project-files/docker/{nid}" if base else "?"
        chk("X10", "DELETE 运行态节点 -> 204 空体; 容器+目录摘除",
            st == 204 and not body and gone and (not base or not os.path.isdir(d)),
            f"{st} body={str(body)[:50]} removed={gone} dir={os.path.isdir(d) if base else '?'}")

        # X11 已删节点 404 三连
        ok3, got3 = True, []
        for meth, suffix in (("GET", ""), ("DELETE", ""), ("POST", "/start")):
            st, body = M.api(meth, f"/projects/{pid}/nodes/{nid}" + suffix)
            ok3 = ok3 and st == 404 and isinstance(body, dict) and body.get("code") == "node_not_found"
            got3.append(f"{meth}{suffix}:{st}/{body.get('code') if isinstance(body, dict) else body}")
        chk("X11", "GET/DELETE/start 已删节点 -> 404 node_not_found", ok3, " ".join(got3))

        # X12 删项目
        st, body = M.api("DELETE", f"/projects/{pid}")
        chk("X12", "DELETE project -> 204 空体", st == 204 and not body, f"{st} {str(body)[:80]}")

        # X13 已删/不存在项目 404 三连
        ok3, got3 = True, []
        for meth, path in (("GET", f"/projects/{pid}"), ("DELETE", f"/projects/{pid}"),
                           ("DELETE", "/projects/99999999-9999-9999-9999-999999999999")):
            st, body = M.api(meth, path)
            ok3 = ok3 and st == 404 and isinstance(body, dict) and body.get("code") == "project_not_found"
            got3.append(f"{meth}:{st}/{body.get('code') if isinstance(body, dict) else body}")
        chk("X13", "GET/DELETE 已删 + DELETE 不存在项目 -> 404 project_not_found", ok3, " ".join(got3))

        # X14 六面残留审计（文件系统真相，不信 204）+ 延迟复查
        def residue_scan():
            hits = []
            if base and os.path.isdir(base):
                for root, dirs, files in os.walk(base):
                    for n_ in dirs + files:
                        if pid in n_:
                            hits.append(os.path.join(root, n_))
            gl = os.path.expanduser("~/.local/share/GNS3")
            g_hits = []
            if os.path.isdir(gl):
                for root, dirs, files in os.walk(gl):
                    for n_ in dirs + files:
                        if pid in n_:
                            g_hits.append(os.path.join(root, n_))
            db_hits, db_note = -1, ""
            dbs = sorted(glob.glob(os.path.expanduser("~/.config/GNS3/*/gns3_controller.db")), key=os.path.getmtime)
            if dbs:
                dbf = dbs[-1]; db_note = os.path.basename(os.path.dirname(dbf))
                rc, o = M.sh(["grep", "-ac", pid, dbf])
                db_hits = int(o) if o.strip().isdigit() else -1
            rc, outv = M.sh(["docker", "volume", "ls", "-q"])
            new_vols = sorted(set(outv.split()) - vol_before)
            rc, outc = M.sh(["docker", "ps", "-a", "--format", "{{.Names}}"])
            pid_containers = [l for l in outc.splitlines() if pid in l]
            return dict(tree=len(hits), tree_hits=hits[:3], global_dir=len(g_hits), db=f"{db_hits}({db_note})",
                        vols=new_vols[:5], containers=pid_containers)
        time.sleep(10)
        rs1 = residue_scan()
        chk("X14", f"残留六面即时审计 {rs1}", rs1["tree"] == 0 and rs1["global_dir"] == 0
            and rs1["db"].startswith("0") and not rs1["vols"] and not rs1["containers"], str(rs1))
        time.sleep(15)
        rs2 = residue_scan()
        chk("X14b", f"残留六面延迟 15s 复查 {rs2}", rs2["tree"] == 0 and rs2["global_dir"] == 0
            and rs2["db"].startswith("0") and not rs2["vols"] and not rs2["containers"], str(rs2))

        # X15 全服孤儿扫描（uuid 取 rsplit 末段——节点名可含点）
        st, pl = M.api("GET", "/projects")
        live = {p_["project_id"] for p_ in pl or []}
        rc, outc = M.sh(["docker", "ps", "-a", "--format", "{{.Names}}"])
        orphans = []
        for line in outc.splitlines():
            if line.startswith("GNS3."):
                puuid = line.rsplit(".", 1)[-1]
                if puuid and puuid not in live:
                    orphans.append("container:" + line)
        if base and os.path.isdir(base):
            for d_ in os.listdir(base):
                if d_ not in live:
                    orphans.append("dir:" + d_)
        chk("X15", f"全服孤儿扫描（容器/目录）{orphans or '零孤儿'}", not orphans, str(orphans[:5]))

    except Exception as e:
        chk("X99", "harness exception", False, repr(e)[:200])
    finally:
        # best-effort cleanup：主流程中断时把项目收掉
        if pid:
            st, _ = M.api("DELETE", f"/projects/{pid}")
            if st not in (204, 404):
                print(f"cleanup: project delete {st}（需人工处理）", flush=True)

    fails = [c_ for c_ in checks if not c_["ok"]]
    print(f"\n{'='*60}", flush=True)
    print(f"cJunosEvolved standalone verdict: {'ALL-GREEN' if not fails else f'{len(fails)} FAIL'} / {len(checks)} checks", flush=True)
    for f_ in fails:
        print(f"  FAIL {f_['ref']}: {f_['check']}  got: {f_['got'][:160]}", flush=True)
    with open(os.path.join(outdir, "state.json"), "w") as f:
        json.dump(checks, f, indent=1, ensure_ascii=False)
    print(f"artifacts: {outdir}", flush=True)
    return 0 if not fails else 1

if __name__ == "__main__":
    sys.exit(main())

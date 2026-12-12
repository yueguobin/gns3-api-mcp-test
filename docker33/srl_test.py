#!/usr/bin/env python3
"""SR Linux 单独复测（docker33 补充口径，对位 xrd_test.py）。

matrix.py EXCLUDED 排除 SRLinux（SKIP_INIT NOS 不进通用 roster）；本脚本按
3.1.0a8 当前口径对它单跑全链：四参数 PUT + commit save 持久化 + stop/关开环
/plain-restart 三环 + Phase E 契约要项 + 六面残留审计。复用 matrix.py 成熟件。

【通道定案（12-10，srl_cli_test.py 先行验证）】
- console_type=docker_exec 原样禁手术；netmiko gns3_srl_telnet（srl_telnet.py：
  NokiaSrosTelnet 子类，唯一改动=telnet_login 终结符放宽 `#[^\\n]*$` 吃 prompt
  尾部 ANSI）直连 console 端口；
- server 侧 docker_exec console（`_LazyExecTelnetServer`）：exec(sr_cli) 首连接
  才拉起、全客户端广播共享一个会话；CLI 退出（quit/300s idle）后下一连接重建
  全新 exec——活会话/新会话两种形态登录均走通；
- SR OS 驱动 session_preparation 发的 environment 命令在 sr_cli 上 Unknown
  token，纯噪音无害。

【schema 定案（v26.7.1-554 实证）】hostname 叶子 = **/system/name/host-name**
（`hostname`/`host-name` 直挂 /system 根均 Unknown token；candidate 进入态
pwc=`[ system ]`，绝对路径命令免疫）。commit save 回显契约 = `Saved current
running configuration as initial (startup) configuration '/etc/opt/srlinux/
config.json'` + `All changes have been committed`，prompt 当场变新 hostname、
[FACTORY] 横幅消失。

【持久化标的】commit save → /etc/opt/srlinux/config.json（模板 extra_volumes
整树 bind，宿主侧 project-files/docker/<nid>/etc/opt/srlinux 写穿实证）。
XRd 的 close 前显式 stop（优雅关机刷盘刚需）对 SRL 保守沿用：config.json 在
commit save 时已落盘，但关停同步性教训（close 内部 stop 走立即 kill 分支）通用。
"""
import glob
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import matrix as M  # noqa: E402
import srl_telnet  # noqa: E402,F401  (注册 gns3_srl_telnet)

from netmiko import ConnectHandler  # noqa: E402

TPL_NAME = "SRLinux"
FIRST_BOOT_MAX = 540   # 实测首启 CLI 可拨 <90s，上限留余
WARM_BOOT_MAX = 420    # 温启动（配置已持久化）
HOSTNAME = "srl33"

checks = []
def chk(ref, desc, ok, got=""):
    checks.append({"ref": ref, "check": desc, "ok": bool(ok), "got": str(got)[:250]})
    print(f"[S ] {'PASS' if ok else 'FAIL'}  {ref}  {desc}" + ("" if ok else f"  got: {str(got)[:180]}"), flush=True)
    return ok

def obs(ref, desc, got):
    checks.append({"ref": ref, "check": desc, "ok": True, "obs": str(got)[:250]})
    print(f"[S ] OBS   {ref}  {desc}  got: {str(got)[:160]}", flush=True)

# ---------------------------------------------------------------- SRL probes
def srl_connect(port):
    try:
        return ConnectHandler(device_type="gns3_srl_telnet", host="127.0.0.1", port=port,
                              global_delay_factor=2, timeout=90), ""
    except Exception as e:
        return None, repr(e)[:200]

def srl_cli(port, cmds, timeout=90):
    """单会话：登录→quit discard 清残留 candidate→逐条 send_command_timing→断开。
    返回 (rc, 全部输出)。"""
    conn, err = srl_connect(port)
    if conn is None:
        return 1, err
    outs = []
    try:
        conn.send_command_timing("quit discard", delay_factor=2, read_timeout=30)
        for cmd in cmds:
            o = conn.send_command_timing(cmd, delay_factor=3, max_loops=1500, read_timeout=timeout)
            outs.append(f"%% {cmd}\n{o or ''}")
    finally:
        try:
            conn.disconnect()
        except Exception:
            pass
    return 0, "\n".join(outs).replace("\r\n", "\n").replace("\r", "\n")

def srl_ready(port, c, max_s):
    """轮询直到 sr_cli 应答 show version（容器必须全程 running）。"""
    end = time.time() + max_s
    t0 = time.time()
    last = ""
    while time.time() < end:
        s = M.inspect_state(c)
        if s is None or s["status"] != "running":
            return {"ready": False, "why": f"container not running: {s}", "secs": round(time.time() - t0)}
        conn, err = srl_connect(port)
        if conn is not None:
            try:
                out = conn.send_command_timing("show version", delay_factor=3, max_loops=1200, read_timeout=60)
                last = out or ""
                if "SR Linux" in last:
                    host = (re.search(r"^Hostname\s*:\s*(\S+)", last, re.M) or [None, "?"])[1]
                    return {"ready": True, "secs": round(time.time() - t0), "banner": f"Hostname={host}"}
            finally:
                try:
                    conn.disconnect()
                except Exception:
                    pass
        time.sleep(15)
    return {"ready": False, "why": "timeout", "secs": round(time.time() - t0), "tail": last[-300:]}

def hostname_state(port):
    """正控：info from state /system name 含 hostname。返回 (ok, 输出)。"""
    rc, out = srl_cli(port, ["info from state /system name"])
    return (rc == 0 and HOSTNAME in out), out

def params_checks(c):
    """四参数容器内功能核查（Ubuntu 基底镜像，sh 全可用）。"""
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
    ck["srl_mounts"] = [m["Destination"] for m in M.mounts(c)
                        if m.get("Destination") in ("/etc/opt/srlinux", "/var/log/srlinux", "/opt/srlinux/appmgr")]
    return ck

# ---------------------------------------------------------------- main flow
def main():
    run_id = time.strftime("%Y%m%d-%H%M%S")
    outdir = os.path.join(M.WORKDIR, "out", f"run-{run_id}-srl")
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
    tid = tpl["template_id"]
    print(f"template: {TPL_NAME} = {tid}", flush=True)

    rc, outv0 = M.sh(["docker", "volume", "ls", "-q"])
    vol_before = set(outv0.split())

    pid = None
    try:
        # S01 project
        st, proj = M.api("POST", "/projects", {"name": f"matrix33-srl-{time.strftime('%H%M%S')}", "auto_close": False})
        pid = proj.get("project_id") if isinstance(proj, dict) else None
        chk("S01", "POST /projects -> 201 opened", st == 201 and bool(pid) and proj.get("status") == "opened", f"{st} {str(proj)[:140]}")

        # S02 node（console_type 保持模板原生 docker_exec，禁止手术）
        st, node = M.api("POST", f"/projects/{pid}/templates/{tid}", {"x": 0, "y": 0})
        nid, name = node.get("node_id"), node.get("name")
        st4, node4 = M.api("GET", f"/projects/{pid}/nodes/{nid}")
        ct = node4.get("console_type") if st4 == 200 else "?"
        chk("S02", f"create node -> 201 stopped + console_type 原样({ct})",
            st == 201 and bool(nid) and node.get("status") == "stopped" and ct == tpl.get("console_type"),
            f"{st} {str(node)[:120]}")

        # S03 四参数合并 PUT（模板基线不顶掉——整属性替换教训）
        props = M.merged(tpl)
        style, ok, note = M.put_node_props(pid, nid, props)
        chk("S03", f"四参数 PUT 落位 ({style})", ok, note or "verify failed")

        # S04 首启 + sr_cli ready
        t0 = time.time()
        st, body = M.api("POST", f"/projects/{pid}/nodes/{nid}/start")
        port = None
        for _ in range(10):
            stn, n = M.api("GET", f"/projects/{pid}/nodes/{nid}")
            if stn == 200 and n.get("console"):
                port = n["console"]; break
            time.sleep(2)
        c = M.container_of(name, pid)
        r = srl_ready(port, c, FIRST_BOOT_MAX) if st in (200, 201) and c and port else {"ready": False, "why": f"start {st} c={c} port={port}"}
        chk("S04", f"首启 sr_cli ready ({r.get('secs','?')}s, {r.get('banner','')[:60]})", r["ready"], r.get("why") or r.get("tail", ""))

        # S05 四参数功能核查
        ck = params_checks(c)
        hk = params_hostside(c)
        ck.update({k: v for k, v in hk.items() if k != "srl_mounts"})
        ck["srl_mounts"] = hk["srl_mounts"]
        chk("S05", f"四参数容器内+宿主侧核查 {ck}", all(str(v).startswith("ok") for k, v in ck.items() if k != "srl_mounts"), str(ck))

        # S05b extra_hosts（12-11 server 修复 cd5f551d0 起升级为断言）：skip_init
        # 容器的 /etc/hosts 由 server 代写并 bind（NetworkDisabled 下 Docker 不
        # 生成该文件）——旧"惰性"定案作废；env GNS3_EXTRA_HOSTS 在 skip_init 下
        # 仍是死信（init.sh 跳过），权威机制=bind
        hb = next((m for m in M.mounts(c) if m.get("Destination") == "/etc/hosts"), None)
        rc, o, _ = M.shell_probe(c, "cat /etc/hosts 2>/dev/null || echo NO-FILE")
        inside_ok = ("advhost33.local" in o and "# GNS3_EXTRA_HOSTS_START" in o and "localhost" in o)
        hsrc = (hb or {}).get("Source")
        rc2, o2 = M.sh(["cat", hsrc]) if hsrc else (1, "")
        src_ok = bool(hsrc) and "advhost33.local" in o2 and "# GNS3_EXTRA_HOSTS_START" in o2
        rc, ohc = M.sh(["docker", "inspect", "-f", "{{json .HostConfig.ExtraHosts}}", c])
        chk("S05b", f"extra_hosts skip_init 三面生效 bind={bool(hb)} inside={inside_ok} hostside={src_ok}（HostConfig={ohc[:40]} 恒 null=旁证）",
            bool(hb) and inside_ok and src_ok,
            f"inside={o[:100]!r} src={o2[:100]!r}")
        rc, o = M.sh(["docker", "inspect", "-f", "{{.HostConfig.Privileged}}", c])
        obs("S05c", f"容器 Privileged={o}（模板字段 null=appliance/服务端侧补）", "")
        hits = [m["Destination"] for m in M.mounts(c)
                if m.get("Source") and "/hostvol" in (M.sh(["cat", f"{m['Source']}/.gns3_perms"])[1] or "")]
        obs("S05d", f".gns3_perms /hostvol 前缀扫描: {hits or '零命中'}", "")

        # S06 commit save + 正控（提示符推进不锚定，state+宿主 config.json 双查）
        rc, out = srl_cli(port, ["enter candidate private", "/system {", "name {",
                                 f"host-name {HOSTNAME}", "}", "}", "commit save"], timeout=180)
        ok6, out6 = hostname_state(port)
        src = next((m["Source"] for m in M.mounts(c) if m.get("Destination") == "/etc/opt/srlinux"), None)
        cfg_host = ""
        if src:
            rc2, cfg_host = M.sh(["cat", f"{src}/config.json"])
        carrier = f'"host-name": "{HOSTNAME}"' in cfg_host or f'"host-name":"{HOSTNAME}"' in cfg_host
        chk("S06", f"commit save 定案 hostname={HOSTNAME}（state 正控+宿主 config.json 载体）",
            ok6 and carrier,
            f"commit_out={out[-180:]} state={out6[:100]} carrier={carrier}")

        # S07 运行态 PUT extra_configs -> 409
        st, body = M.api("PUT", f"/projects/{pid}/nodes/{nid}", {"properties": {"extra_configs": [{"target": "/etc/e9.txt", "content": "x"}]}})
        chk("S07", "运行态 extra_configs PUT -> 409 compute_conflict",
            st == 409 and isinstance(body, dict) and body.get("code") == "compute_conflict", f"{st} {str(body)[:160]}")

        # S08 plain-restart：stop→驻留 exited→start→ready+hostname+参数持久
        st, body = M.api("POST", f"/projects/{pid}/nodes/{nid}/stop")
        stopped, exit_code = None, None
        for _ in range(20):
            s = M.inspect_state(c)
            if s and s["status"] == "exited":
                stopped, exit_code = s, s["exit"]; break
            time.sleep(3)
        st2, body2 = M.api("POST", f"/projects/{pid}/nodes/{nid}/start")
        stn, nn = M.api("GET", f"/projects/{pid}/nodes/{nid}")
        port = nn.get("console") or port   # 每步后重取活状态（陈旧预抓教训）
        r = srl_ready(port, c, WARM_BOOT_MAX) if st2 in (200, 201) else {"ready": False, "why": f"restart {st2}"}
        persist, out3 = hostname_state(port)
        chk("S08", f"plain-restart sr_cli ready+hostname 持久 (stop exit={exit_code}, 驻留={stopped is not None}, {r.get('secs','?')}s)",
            st == 200 and stopped is not None and r["ready"] and persist,
            (r.get("why", "") + (f" tail={r.get('tail','')[:150]}" if r.get("tail") else "") + f" persist={persist} {out3[:100]}").strip())
        ck = params_checks(c)
        chk("S08b", f"plain-restart 后参数持久 {ck}", all(str(v).startswith("ok") for v in ck.values()), str(ck))

        # S09 关开环（状态门控版）：显式优雅 stop（XRd 刷盘教训保守沿用）→ close 等
        # project=closed 且容器 destroy → open 等 opened 且容器重建 → start。每步轮询
        # 真实状态到目标态 + 落定缓冲，不 sleep 猜时机。
        def wait_project(want, max_s=60):
            end = time.time() + max_s
            while time.time() < end:
                stp, p = M.api("GET", f"/projects/{pid}")
                if stp == 200 and p.get("status") == want:
                    return True
                time.sleep(2)
            return False
        st_stop, _ = M.api("POST", f"/projects/{pid}/nodes/{nid}/stop")
        ok_stop = False
        end = time.time() + 60
        while time.time() < end:
            s = M.inspect_state(c)
            stn, nn = M.api("GET", f"/projects/{pid}/nodes/{nid}")
            if s and s["status"] == "exited" and nn.get("status") == "stopped":
                ok_stop = True; break
            time.sleep(2)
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
        port = nn.get("console") or port   # 重建后刷新 console 端口（防御性）
        c = M.container_of(name, pid)      # 重取活容器名
        r = srl_ready(port, c, WARM_BOOT_MAX) if st_start in (200, 201) else {"ready": False, "why": f"start {st_start}"}
        persist, out4 = hostname_state(port)
        ck = params_checks(c)
        mounts_ok = {m["Destination"] for m in M.mounts(c)} >= (set(tpl.get("extra_volumes") or []) | {M.TEST_EV, M.TEST_CFG_TARGET}) if c else False
        gates = f"stop={ok_stop} closed={ok_closed}/{st_close} gone={ok_gone} opened={ok_opened}/{st_open} back={ok_back} start={st_start}"
        fail_bits = r.get("why", "")
        if r.get("tail"):
            fail_bits += f" tail={r['tail'][:150]}"
        fail_bits = (fail_bits + f" {gates} persist={persist} mounts_ok={mounts_ok} {str(ck)[:80]}").strip()
        chk("S09", f"关开环(状态门控) sr_cli ready+配置+参数+挂载全持久 ({gates}, {r.get('secs','?')}s)",
            ok_stop and ok_closed and ok_gone and ok_opened and ok_back and st_start in (200, 201)
            and r["ready"] and persist and mounts_ok and all(str(v).startswith("ok") for v in ck.values()),
            fail_bits)

        # S10 运行态删节点
        st, body = M.api("DELETE", f"/projects/{pid}/nodes/{nid}")
        gone = False
        for _ in range(10):
            if M.inspect_state(c) is None:
                gone = True; break
            time.sleep(3)
        base = M._projects_base(c) if c else None
        d = f"{base}/{pid}/project-files/docker/{nid}" if base else "?"
        chk("S10", "DELETE 运行态节点 -> 204 空体; 容器+目录摘除",
            st == 204 and not body and gone and (not base or not os.path.isdir(d)),
            f"{st} body={str(body)[:50]} removed={gone} dir={os.path.isdir(d) if base else '?'}")

        # S11 已删节点 404 三连
        ok3, got3 = True, []
        for meth, suffix in (("GET", ""), ("DELETE", ""), ("POST", "/start")):
            st, body = M.api(meth, f"/projects/{pid}/nodes/{nid}" + suffix)
            ok3 = ok3 and st == 404 and isinstance(body, dict) and body.get("code") == "node_not_found"
            got3.append(f"{meth}{suffix}:{st}/{body.get('code') if isinstance(body, dict) else body}")
        chk("S11", "GET/DELETE/start 已删节点 -> 404 node_not_found", ok3, " ".join(got3))

        # S12 删项目
        st, body = M.api("DELETE", f"/projects/{pid}")
        chk("S12", "DELETE project -> 204 空体", st == 204 and not body, f"{st} {str(body)[:80]}")

        # S13 已删/不存在项目 404 三连
        ok3, got3 = True, []
        for meth, path in (("GET", f"/projects/{pid}"), ("DELETE", f"/projects/{pid}"),
                           ("DELETE", "/projects/99999999-9999-9999-9999-999999999999")):
            st, body = M.api(meth, path)
            ok3 = ok3 and st == 404 and isinstance(body, dict) and body.get("code") == "project_not_found"
            got3.append(f"{meth}:{st}/{body.get('code') if isinstance(body, dict) else body}")
        chk("S13", "GET/DELETE 已删 + DELETE 不存在项目 -> 404 project_not_found", ok3, " ".join(got3))

        # S14 六面残留审计（文件系统真相，不信 204）+ 延迟复查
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
        chk("S14", f"残留六面即时审计 {rs1}", rs1["tree"] == 0 and rs1["global_dir"] == 0
            and rs1["db"].startswith("0") and not rs1["vols"] and not rs1["containers"], str(rs1))
        time.sleep(15)
        rs2 = residue_scan()
        chk("S14b", f"残留六面延迟 15s 复查 {rs2}", rs2["tree"] == 0 and rs2["global_dir"] == 0
            and rs2["db"].startswith("0") and not rs2["vols"] and not rs2["containers"], str(rs2))

        # S15 全服孤儿扫描（uuid 取 rsplit 末段——节点名可含点）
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
        chk("S15", f"全服孤儿扫描（容器/目录）{orphans or '零孤儿'}", not orphans, str(orphans[:5]))

    except Exception as e:
        chk("S99", "harness exception", False, repr(e)[:200])
    finally:
        if pid:
            st, _ = M.api("DELETE", f"/projects/{pid}")
            if st not in (204, 404):
                print(f"cleanup: project delete {st}（需人工处理）", flush=True)

    fails = [c_ for c_ in checks if not c_["ok"]]
    print(f"\n{'='*60}", flush=True)
    print(f"SRLinux standalone verdict: {'ALL-GREEN' if not fails else f'{len(fails)} FAIL'} / {len(checks)} checks", flush=True)
    for f_ in fails:
        print(f"  FAIL {f_['ref']}: {f_['check']}  got: {f_['got'][:160]}", flush=True)
    with open(os.path.join(outdir, "state.json"), "w") as f:
        json.dump(checks, f, indent=1, ensure_ascii=False)
    print(f"artifacts: {outdir}", flush=True)
    return 0 if not fails else 1

if __name__ == "__main__":
    sys.exit(main())

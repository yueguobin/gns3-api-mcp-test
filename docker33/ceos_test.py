#!/usr/bin/env python3
"""cEOS 单独复测（docker33 补充口径，对位 srl_test.py / xrd_test.py）。

matrix.py EXCLUDED 预留了 cEOS（SKIP_INIT NOS 不进通用 roster）；本脚本按
3.1.0a8 当前口径对它单跑全链：四参数 PUT + write memory 持久化 + stop/关开环
/plain-restart 三环 + Phase E 契约要项 + 六面残留审计。复用 matrix.py 成熟件。

【通道定案（12-10，ceos_netmiko_test.py 先行验证 3/3）】
- console_type=docker_exec 原样禁手术；netmiko **arista_eos_telnet**（netmiko
  4.7 内置 AristaTelnet 类）直连 console 端口，零登录零凭据；**首连落
  `cEOS-1>`（exec 模式），须显式 enable**（12-10 更正：早上首连见 `#` 是共享
  exec 会话残留 enable 态——server 侧 docker_exec 全客户端广播共享一会话，
  用户 WebUI 早已 enable 过；全新节点全新会话落 `>`，configure/write memory
  在 `>` 全 Invalid input，harness ceos_cli 必须先 conn.enable()）；
- 模板自带 netmiko_device_type=arista_eos（SSH-only 型）被 MCP device 工具双闸
  第一道拦下属正确行为：paramiko 读 banner 撞 telnet IAC 0xff 必死（T2 实锤）。
  MCP 放行修法=白名单加 arista_eos_telnet（fortigate_telnet 先例）；
- 首字节带 \\x1b[H\\x1b[2J 清屏 ANSI 尾，arista 驱动 prompt 检测不受影响；
  驱动 session_preparation 自带 terminal length 0，无分页坑。

【schema/持久化定案】CLI 全 EOS 语法：configure terminal / hostname X / end /
write memory。持久化标的 = /mnt/flash（模板 extra_volumes 整树 bind），write
memory 落 /mnt/flash/startup-config，宿主侧 project-files/docker/<nid>/mnt/flash
写穿。接口映射 eth0=Ma1 eth1..7=Et1..Et7（INTFTYPE=eth）。
XRd 的 close 前显式 stop（优雅关机刷盘教训）对 cEOS 保守沿用。
"""
import glob
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import matrix as M  # noqa: E402

from netmiko import ConnectHandler  # noqa: E402

TPL_NAME = "cEOS"
FIRST_BOOT_MAX = 540   # 实测首启 CLI 可拨 ~1-2min，上限留余
WARM_BOOT_MAX = 420    # 温启动（配置已持久化）
HOSTNAME = "ceos33"
PERSIST_MOUNT = "/mnt/flash"

checks = []
def chk(ref, desc, ok, got=""):
    checks.append({"ref": ref, "check": desc, "ok": bool(ok), "got": str(got)[:250]})
    print(f"[C ] {'PASS' if ok else 'FAIL'}  {ref}  {desc}" + ("" if ok else f"  got: {str(got)[:180]}"), flush=True)
    return ok

def obs(ref, desc, got):
    checks.append({"ref": ref, "check": desc, "ok": True, "obs": str(got)[:250]})
    print(f"[C ] OBS   {ref}  {desc}  got: {str(got)[:160]}", flush=True)

# ---------------------------------------------------------------- cEOS probes
def ceos_connect(port):
    try:
        return ConnectHandler(device_type="arista_eos_telnet", host="127.0.0.1", port=port,
                              global_delay_factor=2, timeout=30), ""
    except Exception as e:
        return None, repr(e)[:200]

def ceos_cli(port, cmds, timeout=90):
    """单会话：登录→enable→逐条 send_command_timing→断开。返回 (rc, 全部输出)。
    【12-10 定案】全新 exec 会话落 `cEOS-1>`（exec 模式）——早上首连见 `#` 是
    共享会话残留的 enable 态，不是首连缺省；configure/write memory 在 `>` 全
    Invalid input (privileged mode required)，必须显式 enable。netmiko 对已
    在 enable 的会话自动跳过，`>`/`#` 两形态都稳。"""
    conn, err = ceos_connect(port)
    if conn is None:
        return 1, err
    outs = []
    try:
        try:
            conn.enable()
        except Exception:
            pass   # 已在 enable 或会话态异常不阻断主流程
        for cmd in cmds:
            o = conn.send_command_timing(cmd, delay_factor=3, max_loops=1500, read_timeout=timeout)
            outs.append(f"%% {cmd}\n{o or ''}")
    finally:
        try:
            conn.disconnect()
        except Exception:
            pass
    return 0, "\n".join(outs).replace("\r\n", "\n").replace("\r", "\n")

def ceos_ready(port, c, max_s):
    """轮询直到 EOS Cli 应答 show version（容器必须全程 running）。"""
    end = time.time() + max_s
    t0 = time.time()
    last = ""
    while time.time() < end:
        s = M.inspect_state(c)
        if s is None or s["status"] != "running":
            return {"ready": False, "why": f"container not running: {s}", "secs": round(time.time() - t0)}
        conn, err = ceos_connect(port)
        if conn is not None:
            try:
                out = conn.send_command_timing("show version", delay_factor=3, max_loops=1200, read_timeout=60)
                last = out or ""
                if "cEOSLab" in last or "Arista" in last:
                    sw = (re.search(r"Software image version:\s*(\S+)", last) or [None, "?"])[1]
                    return {"ready": True, "secs": round(time.time() - t0), "banner": f"image={sw}"}
            except Exception:
                pass
            finally:
                try:
                    conn.disconnect()
                except Exception:
                    pass
        time.sleep(15)
    return {"ready": False, "why": "timeout", "secs": round(time.time() - t0), "tail": last[-300:]}

def hostname_state(port, retries=5, gap=10):
    """正控：show running-config | include hostname 含 ceos33。返回 (ok, 最后输出)。
    【12-10 定案】温启动刚 ready（show version 已通）时 config agent 可能仍在
    装载 startup-config——show running-config 瞬时回空（C08 33s 温启实测：
    prompt 已是 ceos33# 而 pipe 回空），重试即得；真丢了则 5×10s 后如实判 FAIL。"""
    out_last = ""
    for _ in range(retries):
        rc, out = ceos_cli(port, ["show running-config | include hostname"])
        out_last = out
        if rc == 0 and f"hostname {HOSTNAME}" in out:
            return True, out
        time.sleep(gap)
    return False, out_last

def params_checks(c):
    """四参数容器内功能核查（cEOS 全量 Linux 基底，sh/bash 全可用）。"""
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
    ck["ceos_mounts"] = [m["Destination"] for m in M.mounts(c)
                         if m.get("Destination") in (PERSIST_MOUNT, M.TEST_EV, M.TEST_CFG_TARGET)]
    return ck

# ---------------------------------------------------------------- main flow
def main():
    run_id = time.strftime("%Y%m%d-%H%M%S")
    outdir = os.path.join(M.WORKDIR, "out", f"run-{run_id}-ceos")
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
    print(f"template: {TPL_NAME} = {tid} (image={tpl.get('image')}, "
          f"netmiko_device_type={tpl.get('netmiko_device_type')})", flush=True)

    rc, outv0 = M.sh(["docker", "volume", "ls", "-q"])
    vol_before = set(outv0.split())

    pid = None
    try:
        # C01 project
        st, proj = M.api("POST", "/projects", {"name": f"matrix33-ceos-{time.strftime('%H%M%S')}", "auto_close": False})
        pid = proj.get("project_id") if isinstance(proj, dict) else None
        chk("C01", "POST /projects -> 201 opened", st == 201 and bool(pid) and proj.get("status") == "opened", f"{st} {str(proj)[:140]}")

        # C02 node（console_type 保持模板原生 docker_exec，禁止手术）
        st, node = M.api("POST", f"/projects/{pid}/templates/{tid}", {"x": 0, "y": 0})
        nid, name = node.get("node_id"), node.get("name")
        st4, node4 = M.api("GET", f"/projects/{pid}/nodes/{nid}")
        ct = node4.get("console_type") if st4 == 200 else "?"
        chk("C02", f"create node -> 201 stopped + console_type 原样({ct})",
            st == 201 and bool(nid) and node.get("status") == "stopped" and ct == tpl.get("console_type"),
            f"{st} {str(node)[:120]}")

        # C03 四参数合并 PUT（模板基线不顶掉——整属性替换教训）
        props = M.merged(tpl)
        style, ok, note = M.put_node_props(pid, nid, props)
        chk("C03", f"四参数 PUT 落位 ({style})", ok, note or "verify failed")

        # C04 首启 + EOS Cli ready
        t0 = time.time()
        st, body = M.api("POST", f"/projects/{pid}/nodes/{nid}/start")
        port = None
        for _ in range(10):
            stn, n = M.api("GET", f"/projects/{pid}/nodes/{nid}")
            if stn == 200 and n.get("console"):
                port = n["console"]; break
            time.sleep(2)
        c = M.container_of(name, pid)
        r = ceos_ready(port, c, FIRST_BOOT_MAX) if st in (200, 201) and c and port else {"ready": False, "why": f"start {st} c={c} port={port}"}
        chk("C04", f"首启 arista_eos_telnet ready ({r.get('secs','?')}s, {r.get('banner','')[:60]})", r["ready"], r.get("why") or r.get("tail", ""))

        # C05 四参数功能核查
        ck = params_checks(c)
        hk = params_hostside(c)
        ck.update({k: v for k, v in hk.items() if k != "ceos_mounts"})
        ck["ceos_mounts"] = hk["ceos_mounts"]
        chk("C05", f"四参数容器内+宿主侧核查 {ck}", all(str(v).startswith("ok") for k, v in ck.items() if k != "ceos_mounts"), str(ck))

        # C05b extra_hosts 惰性观察（SKIP_INIT 先例，用户裁定记录不判）
        rc, o, _ = M.shell_probe(c, "printenv GNS3_EXTRA_HOSTS || echo MISSING")
        env_got = o[:60]
        rc, o, _ = M.shell_probe(c, "grep advhost33 /etc/hosts || echo NO-ENTRY")
        hosts_got = o[:60]
        rc, o = M.sh(["docker", "inspect", "-f", "{{json .HostConfig.ExtraHosts}}", c])
        hc_got = o[:60]
        obs("C05b", f"extra_hosts: env={env_got} /etc/hosts={hosts_got} HostConfig={hc_got}", "")
        rc, o = M.sh(["docker", "inspect", "-f", "{{.HostConfig.Privileged}}", c])
        obs("C05c", f"容器 Privileged={o}（模板字段 null=appliance/服务端侧补）", "")
        hits = [m["Destination"] for m in M.mounts(c)
                if m.get("Source") and "/hostvol" in (M.sh(["cat", f"{m['Source']}/.gns3_perms"])[1] or "")]
        obs("C05d", f".gns3_perms /hostvol 前缀扫描: {hits or '零命中'}", "")

        # C06 write memory 持久化 + 正控（running-config state + 宿主 startup-config 载体双查）
        rc, out = ceos_cli(port, ["configure terminal", f"hostname {HOSTNAME}", "end", "write memory"], timeout=180)
        ok6, out6 = hostname_state(port)
        src = next((m["Source"] for m in M.mounts(c) if m.get("Destination") == PERSIST_MOUNT), None)
        cfg_host = ""
        if src:
            rc2, cfg_host = M.sh(["cat", f"{src}/startup-config"])
        carrier = f"hostname {HOSTNAME}" in cfg_host
        chk("C06", f"write memory 定案 hostname={HOSTNAME}（state 正控+宿主 startup-config 载体）",
            ok6 and carrier,
            f"cfg_out={out[-180:]} state={out6[:100]} carrier={carrier}")

        # C07 运行态 PUT extra_configs -> 409
        st, body = M.api("PUT", f"/projects/{pid}/nodes/{nid}", {"properties": {"extra_configs": [{"target": "/etc/e9.txt", "content": "x"}]}})
        chk("C07", "运行态 extra_configs PUT -> 409 compute_conflict",
            st == 409 and isinstance(body, dict) and body.get("code") == "compute_conflict", f"{st} {str(body)[:160]}")

        # C08 plain-restart：stop→驻留 exited→start→ready+hostname+参数持久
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
        r = ceos_ready(port, c, WARM_BOOT_MAX) if st2 in (200, 201) else {"ready": False, "why": f"restart {st2}"}
        persist, out3 = hostname_state(port)
        chk("C08", f"plain-restart arista_eos_telnet ready+hostname 持久 (stop exit={exit_code}, 驻留={stopped is not None}, {r.get('secs','?')}s)",
            st == 200 and stopped is not None and r["ready"] and persist,
            (r.get("why", "") + (f" tail={r.get('tail','')[:150]}" if r.get("tail") else "") + f" persist={persist} {out3[:100]}").strip())
        ck = params_checks(c)
        chk("C08b", f"plain-restart 后参数持久 {ck}", all(str(v).startswith("ok") for v in ck.values()), str(ck))

        # C09 关开环（状态门控版）：显式优雅 stop（XRd 刷盘教训保守沿用）→ close 等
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
        r = ceos_ready(port, c, WARM_BOOT_MAX) if st_start in (200, 201) else {"ready": False, "why": f"start {st_start}"}
        persist, out4 = hostname_state(port)
        ck = params_checks(c)
        mounts_ok = {m["Destination"] for m in M.mounts(c)} >= (set(tpl.get("extra_volumes") or []) | {M.TEST_EV, M.TEST_CFG_TARGET}) if c else False
        gates = f"stop={ok_stop} closed={ok_closed}/{st_close} gone={ok_gone} opened={ok_opened}/{st_open} back={ok_back} start={st_start}"
        fail_bits = r.get("why", "")
        if r.get("tail"):
            fail_bits += f" tail={r['tail'][:150]}"
        fail_bits = (fail_bits + f" {gates} persist={persist} mounts_ok={mounts_ok} {str(ck)[:80]}").strip()
        chk("C09", f"关开环(状态门控) arista_eos_telnet ready+配置+参数+挂载全持久 ({gates}, {r.get('secs','?')}s)",
            ok_stop and ok_closed and ok_gone and ok_opened and ok_back and st_start in (200, 201)
            and r["ready"] and persist and mounts_ok and all(str(v).startswith("ok") for v in ck.values()),
            fail_bits)

        # C10 运行态删节点
        st, body = M.api("DELETE", f"/projects/{pid}/nodes/{nid}")
        gone = False
        for _ in range(10):
            if M.inspect_state(c) is None:
                gone = True; break
            time.sleep(3)
        base = M._projects_base(c) if c else None
        d = f"{base}/{pid}/project-files/docker/{nid}" if base else "?"
        chk("C10", "DELETE 运行态节点 -> 204 空体; 容器+目录摘除",
            st == 204 and not body and gone and (not base or not os.path.isdir(d)),
            f"{st} body={str(body)[:50]} removed={gone} dir={os.path.isdir(d) if base else '?'}")

        # C11 已删节点 404 三连
        ok3, got3 = True, []
        for meth, suffix in (("GET", ""), ("DELETE", ""), ("POST", "/start")):
            st, body = M.api(meth, f"/projects/{pid}/nodes/{nid}" + suffix)
            ok3 = ok3 and st == 404 and isinstance(body, dict) and body.get("code") == "node_not_found"
            got3.append(f"{meth}{suffix}:{st}/{body.get('code') if isinstance(body, dict) else body}")
        chk("C11", "GET/DELETE/start 已删节点 -> 404 node_not_found", ok3, " ".join(got3))

        # C12 删项目
        st, body = M.api("DELETE", f"/projects/{pid}")
        chk("C12", "DELETE project -> 204 空体", st == 204 and not body, f"{st} {str(body)[:80]}")

        # C13 已删/不存在项目 404 三连
        ok3, got3 = True, []
        for meth, path in (("GET", f"/projects/{pid}"), ("DELETE", f"/projects/{pid}"),
                           ("DELETE", "/projects/99999999-9999-9999-9999-999999999999")):
            st, body = M.api(meth, path)
            ok3 = ok3 and st == 404 and isinstance(body, dict) and body.get("code") == "project_not_found"
            got3.append(f"{meth}:{st}/{body.get('code') if isinstance(body, dict) else body}")
        chk("C13", "GET/DELETE 已删 + DELETE 不存在项目 -> 404 project_not_found", ok3, " ".join(got3))

        # C14 六面残留审计（文件系统真相，不信 204）+ 延迟复查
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
        chk("C14", f"残留六面即时审计 {rs1}", rs1["tree"] == 0 and rs1["global_dir"] == 0
            and rs1["db"].startswith("0") and not rs1["vols"] and not rs1["containers"], str(rs1))
        time.sleep(15)
        rs2 = residue_scan()
        chk("C14b", f"残留六面延迟 15s 复查 {rs2}", rs2["tree"] == 0 and rs2["global_dir"] == 0
            and rs2["db"].startswith("0") and not rs2["vols"] and not rs2["containers"], str(rs2))

        # C15 全服孤儿扫描（uuid 取 rsplit 末段——节点名可含点）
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
        chk("C15", f"全服孤儿扫描（容器/目录）{orphans or '零孤儿'}", not orphans, str(orphans[:5]))

    except Exception as e:
        chk("C99", "harness exception", False, repr(e)[:200])
    finally:
        if pid:
            st, _ = M.api("DELETE", f"/projects/{pid}")
            if st not in (204, 404):
                print(f"cleanup: project delete {st}（需人工处理）", flush=True)

    fails = [c_ for c_ in checks if not c_["ok"]]
    print(f"\n{'='*60}", flush=True)
    print(f"cEOS standalone verdict: {'ALL-GREEN' if not fails else f'{len(fails)} FAIL'} / {len(checks)} checks", flush=True)
    for f_ in fails:
        print(f"  FAIL {f_['ref']}: {f_['check']}  got: {f_['got'][:160]}", flush=True)
    with open(os.path.join(outdir, "state.json"), "w") as f:
        json.dump(checks, f, indent=1, ensure_ascii=False)
    print(f"artifacts: {outdir}", flush=True)
    return 0 if not fails else 1

if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""XRd Control Plane 单独复测（docker33 补充口径）。

matrix.py EXCLUDED 排除 XRd（SKIP_INIT NOS 不进通用 roster）；本脚本按 3.1.0a8
当前口径对它单跑全链：四参数 PUT + XR 配置提交持久化 + stop/关开环/plain-restart
三环 + Phase E 契约要项 + 六面残留审计。复用 matrix.py 成熟件（api 错误信封、
容器助手、合并语义、残留函数）——先探针定型再断言的原则不变。

12-08 XRd 轮先例（知识入库）：
- extra_hosts 在 SKIP_INIT 模板上惰性（init.sh 不包裹=env 死信），用户裁定为记录
  项不判 FAIL——X05b 只做观察比对；
- docker_exec console 的 XR login 会 flush 预输入，自动化探针不走 console，
  全部走 docker exec stdin 管道喂 /pkg/bin/xr_cli.sh（-c 非一次性入口，禁用）；
- /xr-storage/config|disk1 是模板 extra_volumes（宿主 bind），容器重建不丢；
  首启种子（firstboot.cfg, admin/cisco）仅在 XR config storage 为空时生效。
"""
import glob
import json
import os
import pty
import re
import subprocess
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import matrix as M  # noqa: E402

TPL_NAME = "XRd Control Plane"
FIRST_BOOT_MAX = 540   # 模板口径 2-3 分钟，上限 9 分钟
WARM_BOOT_MAX = 420    # 温启动（配置已持久化）
HOSTNAME = "xrd33"

checks = []
def chk(ref, desc, ok, got=""):
    checks.append({"ref": ref, "check": desc, "ok": bool(ok), "got": str(got)[:250]})
    print(f"[X ] {'PASS' if ok else 'FAIL'}  {ref}  {desc}" + ("" if ok else f"  got: {str(got)[:180]}"), flush=True)
    return ok

def obs(ref, desc, got):
    checks.append({"ref": ref, "check": desc, "ok": True, "obs": str(got)[:250]})
    print(f"[X ] OBS   {ref}  {desc}  got: {str(got)[:160]}", flush=True)

# ---------------------------------------------------------------- XR probes
# XRd CLI 自动化四条死路（全部实测）：
#   1) GNS3 console（docker_exec）：login 在 Password: 前 flush 预输入（12-08）
#   2) xr_cli.sh -c 一次性参数：漏到 bash 执行（12-08）
#   3) docker exec -i 纯管道：tty-infra 拒绝，XR CLI 强制 TTY（12-09）
#   4) pty 桥接但 login 前预灌输入：同样被 flush（12-09 pty 首测）
# 正解 = pty 桥接 + 按提示符节奏分段喂：等 Username:(60s)→admin→等 Password:
# →cisco→等提示符→逐条命令（每条等输出稳定）。xr_cli.sh 会话初始化 ~30s。
def xr_cli(c, cmds, timeout=120, user="admin", pw="cisco"):
    """docker exec -it + 宿主侧 pty 桥接。每次 exec=新会话=完整 login。"""
    master, slave = pty.openpty()
    proc = subprocess.Popen(["docker", "exec", "-it", c, "/pkg/bin/xr_cli.sh"],
                            stdin=slave, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    os.close(slave)
    buf = bytearray()
    lock = threading.Lock()
    def reader():
        while True:
            d = proc.stdout.read(4096)
            if not d:
                break
            with lock:
                buf.extend(d)
    threading.Thread(target=reader, daemon=True).start()

    def snap():
        with lock:
            return bytes(buf).decode(errors="replace")

    def seen(pat, sec):
        rx = re.compile(pat)
        end = time.time() + sec
        while time.time() < end:
            if rx.search(snap()):
                return True
            time.sleep(0.3)
        return False

    def send(cmd, sec):
        try:
            os.write(master, cmd.encode() + b"\n")
        except OSError:
            return
        end = time.time() + sec
        n, stable = -1, 0
        while time.time() < end:
            time.sleep(0.7)
            L = len(snap())
            stable = stable + 1 if L == n else 0
            n = L
            if stable >= 2:
                break
        time.sleep(0.5)

    try:
        seen(r"Username:", 60)
        if seen(r"Username:", 1):
            send(user, 15)
            seen(r"Password:", 15)
            send(pw, 25)
        for cmd in cmds:
            send(cmd, timeout)
        time.sleep(0.8)
        try:
            os.write(master, b"exit\n")
        except OSError:
            pass
    finally:
        try:
            proc.terminate()
        except Exception:
            pass
        try:
            os.close(master)
        except Exception:
            pass
    txt = snap()
    txt = re.sub(r"\x1b\[[0-9;?]*[a-zA-Z]", "", txt)   # ANSI 转义剥离
    txt = re.sub(r".\x08", "", txt)                     # 退格回显修正
    txt = txt.replace("\r\n", "\n").replace("\r", "\n")
    return 0, txt

def xr_ready(c, max_s):
    """轮询直到 XR 控制面应答 show version（容器必须全程 running）。"""
    end = time.time() + max_s
    t0 = time.time()
    last = ""
    while time.time() < end:
        s = M.inspect_state(c)
        if s is None or s["status"] != "running":
            return {"ready": False, "why": f"container not running: {s}", "secs": round(time.time() - t0)}
        rc, out = xr_cli(c, ["show version"], timeout=60)
        last = out
        if re.search(r"IOS XR", out, re.I):
            return {"ready": True, "secs": round(time.time() - t0), "banner": out.splitlines()[0][:90] if out else ""}
        time.sleep(15)
    return {"ready": False, "why": "timeout", "secs": round(time.time() - t0), "tail": last[-300:]}

def params_checks(c):
    """四参数容器内功能核查（bash 全可用镜像，无 busybox 回退必要）。"""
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
    ck["xr_storage_mounted"] = [m["Destination"] for m in M.mounts(c) if "xr-storage" in m.get("Destination", "")]
    return ck

# ---------------------------------------------------------------- main flow
def main():
    run_id = time.strftime("%Y%m%d-%H%M%S")
    outdir = os.path.join(M.WORKDIR, "out", f"run-{run_id}-xrd")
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
        # X01 project
        st, proj = M.api("POST", "/projects", {"name": f"matrix33-xrd-{time.strftime('%H%M%S')}", "auto_close": False})
        pid = proj.get("project_id") if isinstance(proj, dict) else None
        chk("X01", "POST /projects -> 201 opened", st == 201 and bool(pid) and proj.get("status") == "opened", f"{st} {str(proj)[:140]}")

        # X02 node
        st, node = M.api("POST", f"/projects/{pid}/templates/{tid}", {"x": 0, "y": 0})
        nid, name = node.get("node_id"), node.get("name")
        chk("X02", "create node -> 201 status=stopped", st == 201 and bool(nid) and node.get("status") == "stopped", f"{st} {str(node)[:140]}")

        # X03 四参数合并 PUT（模板基线不顶掉——整属性替换教训）
        props = M.merged(tpl)
        style, ok, note = M.put_node_props(pid, nid, props)
        chk("X03", f"四参数 PUT 落位 ({style})", ok, note or "verify failed")

        # X04 首启 + XR ready
        t0 = time.time()
        st, body = M.api("POST", f"/projects/{pid}/nodes/{nid}/start")
        c = M.container_of(name, pid)
        r = xr_ready(c, FIRST_BOOT_MAX) if st in (200, 201) and c else {"ready": False, "why": f"start {st} c={c}"}
        chk("X04", f"首启 XR ready ({r.get('secs','?')}s, {r.get('banner','')[:60]})", r["ready"], r.get("why") or r.get("tail", ""))

        # X05 四参数功能核查
        ck = params_checks(c)
        hk = params_hostside(c)
        ck.update({k: v for k, v in hk.items() if k != "xr_storage_mounted"})
        ck["xr_storage_mounts"] = hk["xr_storage_mounted"]
        chk("X05", f"四参数容器内+宿主侧核查 {ck}", all(str(v).startswith("ok") for k, v in ck.items() if k != "xr_storage_mounts"), str(ck))

        # X05b extra_hosts 惰性观察（SKIP_INIT 先例，用户裁定记录不判）
        rc, o, _ = M.shell_probe(c, "printenv GNS3_EXTRA_HOSTS || echo MISSING")
        env_got = o[:60]
        rc, o, _ = M.shell_probe(c, "grep advhost33 /etc/hosts || echo NO-ENTRY")
        hosts_got = o[:60]
        rc, o = M.sh(["docker", "inspect", "-f", "{{json .HostConfig.ExtraHosts}}", c])
        hc_got = o[:60]
        obs("X05b", f"extra_hosts: env={env_got} /etc/hosts={hosts_got} HostConfig={hc_got}", "")
        # 特权与 perms 旁证
        rc, o = M.sh(["docker", "inspect", "-f", "{{.HostConfig.Privileged}}", c])
        obs("X05c", f"容器 Privileged={o}（模板字段 null=appliance/服务端侧补）", "")
        hits = [m["Destination"] for m in M.mounts(c)
                if m.get("Source") and "/hostvol" in (M.sh(["cat", f"{m['Source']}/.gns3_perms"])[1] or "")]
        obs("X05d", f".gns3_perms /hostvol 前缀扫描: {hits or '零命中'}", "")

        # X06 XR 配置提交 + 正控
        rc, out = xr_cli(c, ["configure", f"hostname {HOSTNAME}", "commit", "end"], timeout=180)
        rc2, out2 = xr_cli(c, ["show running-config"], timeout=120)
        committed = re.search(rf"^hostname {HOSTNAME}\s*$", out2, re.M)
        chk("X06", f"XR configure/commit/show-run 定案 hostname={HOSTNAME}", bool(committed),
            f"commit_out={out[-200:]} run_tail={out2[-200:]}")

        # X07 运行态 PUT extra_configs -> 409
        st, body = M.api("PUT", f"/projects/{pid}/nodes/{nid}", {"properties": {"extra_configs": [{"target": "/etc/e9.txt", "content": "x"}]}})
        chk("X07", "运行态 extra_configs PUT -> 409 compute_conflict",
            st == 409 and isinstance(body, dict) and body.get("code") == "compute_conflict", f"{st} {str(body)[:160]}")

        # X08 plain-restart：stop→驻留 exited→start→XR ready+配置+参数持久
        st, body = M.api("POST", f"/projects/{pid}/nodes/{nid}/stop")
        stopped, exit_code = None, None
        for _ in range(20):   # GNS3_STOP_TIMEOUT=40，轮询放宽到 60s
            s = M.inspect_state(c)
            if s and s["status"] == "exited":
                stopped, exit_code = s, s["exit"]; break
            time.sleep(3)
        st2, body2 = M.api("POST", f"/projects/{pid}/nodes/{nid}/start")
        r = xr_ready(c, WARM_BOOT_MAX) if st2 in (200, 201) else {"ready": False, "why": f"restart {st2}"}
        rc3, out3 = xr_cli(c, ["show running-config"], timeout=120)
        persist = bool(re.search(rf"^hostname {HOSTNAME}\s*$", out3, re.M))
        chk("X08", f"plain-restart XR ready+hostname 持久 (stop exit={exit_code}, 驻留={stopped is not None}, {r.get('secs','?')}s)",
            st == 200 and stopped is not None and r["ready"] and persist,
            r.get("why") or f"persist={persist} {out3[-150:]}")
        ck = params_checks(c)
        chk("X08b", f"plain-restart 后参数持久 {ck}", all(str(v).startswith("ok") for v in ck.values()), str(ck))

        # X09 关开环：close→open→start→XR ready+配置+参数持久
        st, _ = M.api("POST", f"/projects/{pid}/close")
        closed = st == 204
        st2, _ = M.api("POST", f"/projects/{pid}/open")
        st3, body3 = M.api("POST", f"/projects/{pid}/nodes/{nid}/start")
        r = xr_ready(c, WARM_BOOT_MAX) if st3 in (200, 201) else {"ready": False, "why": f"start {st3}"}
        rc4, out4 = xr_cli(c, ["show running-config"], timeout=120)
        persist = bool(re.search(rf"^hostname {HOSTNAME}\s*$", out4, re.M))
        ck = params_checks(c)
        mounts_ok = {m["Destination"] for m in M.mounts(c)} >= {M.TEST_EV, "/xr-storage/config", "/xr-storage/disk1", M.TEST_CFG_TARGET}
        chk("X09", f"关开环 XR ready+配置+参数+挂载全持久 (close={closed}, {r.get('secs','?')}s)",
            closed and st2 == 200 and r["ready"] and persist and mounts_ok and all(str(v).startswith("ok") for v in ck.values()),
            r.get("why") or f"persist={persist} mounts_ok={mounts_ok} {str(ck)[:120]}")

        # X10 运行态删节点
        st, body = M.api("DELETE", f"/projects/{pid}/nodes/{nid}")
        gone = False
        for _ in range(10):
            if M.inspect_state(c) is None:
                gone = True; break
            time.sleep(3)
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
    print(f"XRd standalone verdict: {'ALL-GREEN' if not fails else f'{len(fails)} FAIL'} / {len(checks)} checks", flush=True)
    for f_ in fails:
        print(f"  FAIL {f_['ref']}: {f_['check']}  got: {f_['got'][:160]}", flush=True)
    with open(os.path.join(outdir, "state.json"), "w") as f:
        json.dump(checks, f, indent=1, ensure_ascii=False)
    print(f"artifacts: {outdir}", flush=True)
    return 0 if not fails else 1

if __name__ == "__main__":
    sys.exit(main())

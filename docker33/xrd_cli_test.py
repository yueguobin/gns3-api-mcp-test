#!/usr/bin/env python3
"""XRd CLI 命令执行通道单独验证（netmiko 口径，用户定策）。

只测通道，不含 xrd_test.py 17 项全链。通道前提（更正 12-10）：server device
工具链经 PR #3283 已放行 telnet+docker_exec 双通道；本 harness 直连 netmiko
拨号走 telnet 语义，故建节点后先顶层 PUT console_type=telnet 再启动，
netmiko cisco_xr_telnet 直连 console 端口（127.0.0.1:<port>，admin/cisco
首启种子）。
XR CLI 四条死路（console flush / -c 漏 bash / 纯管道 tty-infra / pty 预灌
flush）不再重试。

测试项：
  T1 建项目+节点+console_type telnet 化
  T2 启动 → netmiko 登录成功（首启 2-3 分钟，重试轮询）
  T3 show version 输出含 IOS XR
  T4 show running-config 可取
  T5 configure/hostname/commit/end 提交成功
  T6 show running-config 含 hostname xrd33（提交正控）

项目跑完保留（供 WebUI 复核），不自动删。
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import matrix as M  # noqa: E402

from netmiko import ConnectHandler  # noqa: E402

TPL_NAME = "XRd Control Plane"
HOSTNAME = "xrd33"
BOOT_MAX = 540

results = []
def chk(ref, desc, ok, got=""):
    results.append({"ref": ref, "check": desc, "ok": bool(ok), "got": str(got)[:300]})
    print(f"[T ] {'PASS' if ok else 'FAIL'}  {ref}  {desc}" + ("" if ok else f"  got: {str(got)[:200]}"), flush=True)

def netmiko_try(port, cmd=None, delay=3, max_loops=1200):
    """一次完整登录 + 可选单命令执行。返回 (conn 或 None, 输出, 错误)。"""
    try:
        conn = ConnectHandler(device_type="cisco_xr_telnet", host="127.0.0.1",
                              port=port, username="admin", password="cisco",
                              global_delay_factor=2, timeout=90)
    except Exception as e:   # netmiko 4.x 异常类已改名，宽捕获即可
        return None, "", repr(e)[:180]
    out = ""
    if cmd:
        out = conn.send_command_timing(cmd, delay_factor=delay, max_loops=max_loops, read_timeout=90)
    return conn, out, ""

def main():
    run_id = time.strftime("%Y%m%d-%H%M%S")
    outdir = os.path.join(M.WORKDIR, "out", f"run-{run_id}-xrd-cli")
    os.makedirs(outdir, exist_ok=True)
    log = open(os.path.join(outdir, "run.log"), "w")
    class Tee:
        def write(self, s):
            sys.__stdout__.write(s); log.write(s)
        def flush(self):
            sys.__stdout__.flush(); log.flush()
    sys.stdout = Tee()

    st, tl = M.api("GET", "/templates")
    tpl = next((t for t in tl if t["name"] == TPL_NAME), None)
    if not tpl:
        print(f"FATAL: template {TPL_NAME} not found"); return 1

    # T1 项目 + 节点 + telnet 化
    st, proj = M.api("POST", "/projects", {"name": f"matrix33-xrd-cli-{time.strftime('%H%M%S')}", "auto_close": False})
    pid = proj.get("project_id") if isinstance(proj, dict) else None
    st2, node = M.api("POST", f"/projects/{pid}/templates/{tpl['template_id']}", {"x": 0, "y": 0})
    nid, name = node.get("node_id"), node.get("name")
    st3, body3 = M.api("PUT", f"/projects/{pid}/nodes/{nid}", {"console_type": "telnet"})   # 顶层字段，非 properties 子树
    st4, node4 = M.api("GET", f"/projects/{pid}/nodes/{nid}")
    ct = node4.get("console_type") if st4 == 200 else "?"
    chk("T1", f"项目+节点+console_type=telnet (PUT {st3}, GET console_type={ct}, console={node4.get('console')})",
        st == 201 and st2 == 201 and st3 in (200, 201) and ct == "telnet", f"{st}/{st2}/{st3} {str(body3)[:120]}")
    if ct != "telnet":
        return finish(outdir, outdir)

    # T2 启动 + netmiko 登录（重试轮询）
    st, body = M.api("POST", f"/projects/{pid}/nodes/{nid}/start")
    port = None
    for _ in range(10):
        stn, n = M.api("GET", f"/projects/{pid}/nodes/{nid}")
        if stn == 200 and n.get("console"):
            port = n["console"]; break
        time.sleep(2)
    print(f"start http={st} console_port={port}", flush=True)
    ver, last_err, t0 = "", "", time.time()
    while time.time() - t0 < BOOT_MAX:
        conn, ver, last_err = netmiko_try(port, cmd="show version", delay=2)
        if conn is not None:
            break
        print(f"  boot-wait {int(time.time()-t0)}s: {last_err}", flush=True)
        time.sleep(20)
    chk("T2", f"netmiko 登录成功 ({int(time.time()-t0)}s)" if conn else f"netmiko 登录失败 ({last_err})",
        conn is not None, last_err)
    if conn is None:
        return finish(pid, outdir)

    # T3 show version 含 IOS XR
    chk("T3", "show version 含 IOS XR", "IOS XR" in ver, ver[:150])
    conn.disconnect()

    # T4 show running-config 可取
    conn, out4, err4 = netmiko_try(port, cmd="show running-config", delay=4)
    chk("T4", "show running-config 可取", bool(conn) and ("hostname" in out4 or "!!" in out4),
        err4 or out4[:120])
    conn.disconnect()

    # T5 configure/hostname/commit/end
    conn, _, errc = netmiko_try(port)
    if conn is None:
        chk("T5", f"configure/commit 序列失败（连接）", False, errc)
    else:
        conn.send_command_timing("configure", delay_factor=2, read_timeout=60)
        conn.send_command_timing(f"hostname {HOSTNAME}", delay_factor=2, read_timeout=60)
        commit_out = conn.send_command_timing("commit", delay_factor=5, max_loops=2000, read_timeout=120)
        end_out = conn.send_command_timing("end", delay_factor=2, read_timeout=60)
        # XR 24.4.1 commit 输出=时间戳行+新提示符，不吐 "Commit complete"
        # ——以提示符推进为准，配置真落位由 T6 正控断言
        ok5 = "(config)" in commit_out and end_out.rstrip().endswith("#") and "(config)" not in end_out
        chk("T5", "configure/hostname/commit/end 提交", ok5, f"commit_out={commit_out[:150]} end_out={end_out[:60]}")
        conn.disconnect()

        # T6 提交正控：show running-config 含 hostname
        time.sleep(3)
        conn, out6, err6 = netmiko_try(port, cmd="show running-config", delay=4)
        has = bool(conn) and f"hostname {HOSTNAME}" in out6
        chk("T6", f"show running-config 含 hostname {HOSTNAME}", has,
            err6 or (out6[:200] if conn else "no conn"))
        if conn:
            conn.disconnect()

    return finish(pid, outdir)

def finish(pid, outdir):
    fails = [r for r in results if not r["ok"]]
    print(f"\n{'='*60}", flush=True)
    print(f"XRd CLI(netmiko) verdict: {'ALL-GREEN' if not fails else f'{len(fails)} FAIL'} / {len(results)} checks", flush=True)
    print(f"project 保留供 WebUI 复核: {pid}", flush=True)
    print(f"artifacts: {outdir}", flush=True)
    with open(os.path.join(outdir, "state.json"), "w") as f:
        json.dump(results, f, indent=1, ensure_ascii=False)
    return 0 if not fails else 1

if __name__ == "__main__":
    sys.exit(main())

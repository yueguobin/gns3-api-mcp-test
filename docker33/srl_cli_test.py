#!/usr/bin/env python3
"""SR Linux CLI 通道单独验证（netmiko 口径，XRd 先例同款单元纪律）。

只测通道，不含 srl_test.py 全链。SRL 模板 console_type=docker_exec **原样**，
禁手术（XRd 终局口径：改 telnet 容器起不来）。

【通道定案 12-10】netmiko **nokia_sros_telnet** 直连 console 端口即可：
- server 侧 docker_exec console（vendor_docker_vm.py `_LazyExecTelnetServer`）以
  TCP telnet 语义服务，exec(GNS3_CONSOLE_CMD=sr_cli) 首连接才拉起、全客户端
  广播共享一个 sr_cli 会话；CLI 退出（quit/300s idle 登出）后下一连接重建全新
  exec——两种形态（活会话/新会话）netmiko 均可拨入；
- SR OS 驱动能用是因为 SRL 共享 `A:...#` 提示符形态（子串匹配不吃 ANSI 干扰；
  逐行锚定 `#$` 的自定义类会被 prompt 尾部 ANSI 转义 `\x1b[..` 噎死——首轮
  自制 gns3_srl_telnet 540s 超时的真因）；其 session_preparation 发的 SR OS 系
  environment 命令在 sr_cli 上报 Unknown token，纯噪音无害。

【schema 定案 12-10（v26.7.1-554 实证）】hostname 叶子在 **/system/name/host-name**
（tree /system: `+-- name → host-name`；state 侧 L703 `host-name srlinux` 同源），
`hostname`/`host-name` 直接挂在 /system 根下均 Unknown token。candidate 进入态
pwc=`[ system ]`（factory 期形态），绝对路径命令免疫。commit save 回显契约=
`Saved current running configuration as initial (startup) configuration
'/etc/opt/srlinux/config.json'` + `All changes have been committed`，prompt 当场
变新 hostname、[FACTORY] 横幅消失。

CLI 持久化标的（对位 XRd hostname=xrd33 + /xr-storage 整树挂载）：模板
extra_volumes 已含 /etc/opt/srlinux 整树 bind → commit save 后宿主侧
project-files/docker/<nid>/etc/opt/srlinux/config.json 含 host-name（写穿实证，
无 XRd 式 split-brain）。

测试项：
  T1 建项目+节点+四参数 merged PUT（console_type 不动）
  T2 启动 → nokia_sros_telnet 登录成功（首启轮询）
  T3 show version 含 SR Linux
  T4 enter candidate private + /system/name/host-name + commit save
  T5 info from state /system name = srl33（提交正控，重连接=验证会话共享）
  T6 宿主侧 bind config.json 含 "host-name": "srl33"（持久化载体+写穿实证）

项目跑完保留（供 WebUI 复核），不自动删。
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import matrix as M  # noqa: E402
import srl_telnet  # noqa: E402,F401  (注册 gns3_srl_telnet：telnet_login 终结符放宽，吃 prompt 尾部 ANSI)

from netmiko import ConnectHandler  # noqa: E402

TPL_NAME = "SRLinux"
HOSTNAME = "srl33"
BOOT_MAX = 540

results = []
def chk(ref, desc, ok, got=""):
    results.append({"ref": ref, "check": desc, "ok": bool(ok), "got": str(got)[:300]})
    print(f"[T ] {'PASS' if ok else 'FAIL'}  {ref}  {desc}" + ("" if ok else f"  got: {str(got)[:200]}"), flush=True)

def obs(ref, desc, got):
    results.append({"ref": ref, "check": desc, "ok": True, "obs": str(got)[:300]})
    print(f"[T ] OBS   {ref}  {desc}  got: {str(got)[:160]}", flush=True)

def srl_connect(port):
    """返回 (conn 或 None, 错误串)——异常必须留痕，空吞=诊断盲区（首轮教训）。"""
    try:
        return ConnectHandler(device_type="gns3_srl_telnet", host="127.0.0.1", port=port,
                              global_delay_factor=2, timeout=90), ""
    except Exception as e:
        return None, repr(e)[:220]

def srl_cmd(conn, cmd, delay=3, max_loops=1200):
    """send_command_timing 单命令（不做提示符匹配——hostname 变更会换 base_prompt）。"""
    return conn.send_command_timing(cmd, delay_factor=delay, max_loops=max_loops, read_timeout=90)

def main():
    run_id = time.strftime("%Y%m%d-%H%M%S")
    outdir = os.path.join(M.WORKDIR, "out", f"run-{run_id}-srl-cli")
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

    pid, conn, c = None, None, None
    try:
        # T1 项目 + 节点 + 四参数 merged PUT（console_type 原样禁手术）
        st, proj = M.api("POST", "/projects", {"name": f"matrix33-srl-cli-{time.strftime('%H%M%S')}", "auto_close": False})
        pid = proj.get("project_id") if isinstance(proj, dict) else None
        st2, node = M.api("POST", f"/projects/{pid}/templates/{tpl['template_id']}", {"x": 0, "y": 0})
        nid, name = node.get("node_id"), node.get("name")
        style, ok, note = M.put_node_props(pid, nid, M.merged(tpl))
        st4, node4 = M.api("GET", f"/projects/{pid}/nodes/{nid}")
        ct = node4.get("console_type") if st4 == 200 else "?"
        chk("T1", f"项目+节点+四参数 PUT 落位 ({style}) console_type 原样({ct})",
            st == 201 and st2 == 201 and ok and ct == tpl.get("console_type"),
            note or f"{st}/{st2} {str(node)[:120]}")

        # T2 启动 + nokia_sros_telnet 登录（重试轮询）
        st, body = M.api("POST", f"/projects/{pid}/nodes/{nid}/start")
        port = None
        for _ in range(10):
            stn, n = M.api("GET", f"/projects/{pid}/nodes/{nid}")
            if stn == 200 and n.get("console"):
                port = n["console"]; break
            time.sleep(2)
        c = M.container_of(name, pid)
        print(f"start http={st} console_port={port} container={c}", flush=True)
        t0 = time.time()
        last_err = ""
        while time.time() - t0 < BOOT_MAX:
            conn, last_err = srl_connect(port)
            if conn is not None:
                break
            print(f"  boot-wait {int(time.time()-t0)}s: {last_err}", flush=True)
            time.sleep(15)
        chk("T2", f"gns3_srl_telnet(nokia_sros_telnet 基类) 登录成功 ({int(time.time()-t0)}s)" if conn
            else f"netmiko 登录失败（{BOOT_MAX}s 超时）",
            conn is not None, last_err)
        if conn is None:
            return finish(pid, outdir)

        # T3 show version 含 SR Linux
        ver = srl_cmd(conn, "show version", delay=4)
        chk("T3", "show version 含 SR Linux", "SR Linux" in ver, ver[:200])

        # T4 candidate + /system/name/host-name + commit save
        # 持久流卫生：先清可能残留的 candidate，再开新的（每条独立发，绝对路径免疫 pwc）
        srl_cmd(conn, "quit discard", delay=2)
        outs = []
        for cmd in ("enter candidate private", "/system {", "name {",
                    f"host-name {HOSTNAME}", "}", "}"):
            outs.append((cmd, srl_cmd(conn, cmd, delay=2)))
        commit_out = srl_cmd(conn, "commit save", delay=5, max_loops=2000)
        parse_errs = [c_ for c_, o_ in outs if "Parsing error" in o_ or "Unknown token" in o_]
        obs("T4a", "commit save 回显契约",
            commit_out[:220].replace("\n", " | "))
        chk("T4", "config 流零 Parsing error + commit save 含 Saved 启动配置回显",
            not parse_errs and "Saved" in commit_out and "committed" in commit_out,
            f"parse_errs={parse_errs} commit={commit_out[:150]!r}")

        # T5 提交正控：重连接（验证持久流会话共享）+ info from state
        conn.disconnect()
        time.sleep(3)
        c = M.container_of(name, pid)   # 重取活状态（陈旧预抓教训）
        stn, nn = M.api("GET", f"/projects/{pid}/nodes/{nid}")
        port = nn.get("console") or port
        conn, err5 = srl_connect(port)
        state_out = srl_cmd(conn, "info from state /system name", delay=3) if conn else ""
        if conn:
            conn.disconnect()
        chk("T5", f"info from state /system name = {HOSTNAME}（重连接 OK）",
            bool(conn) and HOSTNAME in state_out,
            err5 or state_out[:150])

        # T6 宿主侧持久化载体：bind 源 config.json 含 host-name（XRd split-brain 反面）
        time.sleep(3)
        c = M.container_of(name, pid)
        src = next((m["Source"] for m in M.mounts(c) if m.get("Destination") == "/etc/opt/srlinux"), None) if c else None
        cfg = ""
        if src:
            rc, cfg = M.sh(["cat", f"{src}/config.json"])
        chk("T6", f"宿主侧 bind config.json 含 host-name={HOSTNAME} (src={src})",
            f'"host-name": "{HOSTNAME}"' in cfg or f'"host-name":"{HOSTNAME}"' in cfg,
            cfg[:200] if cfg else "no bind source or empty config")

    except Exception as e:
        chk("T99", "harness exception", False, repr(e)[:200])
    finally:
        try:
            if conn:
                conn.disconnect()
        except Exception:
            pass

    return finish(pid, outdir)

def finish(pid, outdir):
    fails = [r for r in results if not r["ok"]]
    print(f"\n{'='*60}", flush=True)
    print(f"SRL CLI(netmiko) verdict: {'ALL-GREEN' if not fails else f'{len(fails)} FAIL'} / {len(results)} checks", flush=True)
    print(f"project 保留供 WebUI 复核: {pid}", flush=True)
    print(f"artifacts: {outdir}", flush=True)
    with open(os.path.join(outdir, "state.json"), "w") as f:
        json.dump(results, f, indent=1, ensure_ascii=False)
    return 0 if not fails else 1

if __name__ == "__main__":
    sys.exit(main())

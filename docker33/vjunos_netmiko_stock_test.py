#!/usr/bin/env python3
"""vJunos stock netmiko juniper_junos_telnet 直连 GNS3 console 端口测试（12-13）。

背景：
- MCP device 工具双闸拒绝 stock juniper_junos_telnet（不在 8 类型白名单，
  报错 "not supported for GNS3 console automation ... SSH-only Netmiko device
  types cannot connect"——尽管 netmiko 4.7 存在 telnet 变体类）。
- 用户指令：做基于 juniper junos telnet 的 netmiko 模块，直接 telnet GNS3
  console 端口试。本脚本即该实测：绕开 server device 工具，从测试机直连
  console 代理端口，验证 netmiko 原生 JuniperTelnet 对 vJunos qemu telnet
  串口的适配度（登录/配置推送/commit/重连共享会话）。

对照组：gns3_junos_telnet（自研驱动，889fd1c 修过轮询塌缩）与
node_console_exec（0.3s 行节拍 vs vJunos 串口慢 CLI → 行分裂）。

测试项：
  T1 stock juniper_junos_telnet 直连（console 已登录态 root>）+ show version
  T2 send_config_set 推配置（host-name + root-auth encrypted-password，
     exit_config_mode=False 保持 config mode）
  T3 commit()（stock JuniperBase.commit 等 "commit complete" 标记）
  T4 show configuration 验证配置落盘
  T5 disconnect → reconnect（共享串口会话状态持久，二次 prepare 不迷路）
"""
import os
import re
import sys
import time

from netmiko import ConnectHandler

HOST = "127.0.0.1"
NODES = [("R1", 5003), ("SW1", 5006), ("SW2", 5005)]
ROOT_PW_HASH = (
    "$6$gns3root$Yx8LdyJuwu2O4PfdvukcfXo2QeHRvthhIEbSd8e0Y//Aemwra8rt7nc"
    "WZ5orsrk8cJTe/lP9w7s3kcqtxQzpH/"
)

OUTDIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out",
                      f"run-{time.strftime('%Y%m%d-%H%M%S')}-vjunos-stock-netmiko")
os.makedirs(OUTDIR, exist_ok=True)

results = []


def chk(ref, desc, ok, got=""):
    results.append({"ref": ref, "check": desc, "ok": bool(ok), "got": str(got)[:400]})
    print(f"[T ] {'PASS' if ok else 'FAIL'}  {ref}  {desc}" +
          ("" if ok else f"  got: {str(got)[:200]}"), flush=True)


def connect(port, name):
    slog = os.path.join(OUTDIR, f"session-{name}.log")
    return ConnectHandler(
        device_type="juniper_junos_telnet",
        host=HOST,
        port=port,
        username="root",
        password="",
        timeout=60,
        session_log=slog,
    )


def ensure_operational(conn, name):
    """防御：若共享串口还停在 config mode（上次会话遗留），rollback+exit 清场。"""
    prompt = conn.find_prompt()
    if prompt.strip().endswith("#"):
        out = conn.send_command_timing("rollback 0", read_timeout=30)
        out += conn.send_command_timing("exit", read_timeout=30)
        prompt = conn.find_prompt()
        print(f"    [{name}] config-mode residue cleared -> {prompt.strip()}", flush=True)
    return prompt


def run_node(name, port):
    print("=" * 72)
    print(f"[{name}] 127.0.0.1:{port} stock juniper_junos_telnet", flush=True)

    # ---- T1 直连 + show version ----
    t0 = time.time()
    try:
        conn = connect(port, name)
    except Exception as e:
        chk(f"{name}-T1", "stock juniper_junos_telnet 连接", False, repr(e))
        return
    connect_s = time.time() - t0
    prompt = ensure_operational(conn, name)
    ver = conn.send_command("show version", read_timeout=60)
    ok = "junos" in ver.lower() or "juniper" in ver.lower()
    chk(f"{name}-T1", f"stock 直连+show version（{connect_s:.1f}s 登录, prompt={prompt.strip()}）", ok,
        ver[:120])

    # ---- T2 推配置 ----
    cfg = [
        f"set system host-name {name}",
        f'set system root-authentication encrypted-password "{ROOT_PW_HASH}"',
    ]
    try:
        out = conn.send_config_set(cfg, exit_config_mode=False, read_timeout=60)
        ok = "syntax error" not in out.lower() and "error:" not in out.lower()
        chk(f"{name}-T2", "send_config_set host-name+root-auth（保持 config mode）", ok, out[-200:])
    except Exception as e:
        chk(f"{name}-T2", "send_config_set", False, repr(e))
        conn.disconnect()
        return

    # ---- T3 commit ----
    try:
        t1 = time.time()
        out = conn.commit(and_quit=True)
        dt = time.time() - t1
        ok = "commit complete" in out.lower()
        chk(f"{name}-T3", f"commit() 'commit complete'（{dt:.1f}s）", ok, out[-200:])
    except Exception as e:
        chk(f"{name}-T3", "commit()", False, repr(e))
        conn.disconnect()
        return

    # ---- T4 验证落盘 ----
    try:
        hn = conn.send_command("show configuration system host-name", read_timeout=30)
        ra = conn.send_command("show configuration system root-authentication",
                               read_timeout=30)
        ok_hn = name in hn
        ok_ra = "encrypted-password" in ra
        chk(f"{name}-T4", f"show config 验证（host-name={ok_hn}, root-auth={ok_ra}）",
            ok_hn and ok_ra, (hn + " | " + ra)[:200])
    except Exception as e:
        chk(f"{name}-T4", "verify", False, repr(e))

    conn.disconnect()

    # ---- T5 重连（共享串口会话） ----
    try:
        conn2 = connect(port, name)
        p2 = conn2.find_prompt()
        v2 = conn2.send_command("show configuration system host-name", read_timeout=30)
        ok = name in v2 and ">" in p2
        chk(f"{name}-T5", f"重连共享会话（prompt={p2.strip()}）+ 配置仍在", ok, v2[:120])
        conn2.disconnect()
    except Exception as e:
        chk(f"{name}-T5", "reconnect", False, repr(e))


def main():
    print(f"out={OUTDIR}")
    for name, port in NODES:
        run_node(name, port)
    print("=" * 72)
    total = len(results)
    passed = sum(1 for r in results if r["ok"])
    print(f"TOTAL {passed}/{total}")
    for r in results:
        if not r["ok"]:
            print(f"  FAIL {r['ref']}: {r['check']}  got: {r['got'][:150]}")


if __name__ == "__main__":
    main()

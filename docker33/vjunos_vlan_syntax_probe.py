#!/usr/bin/env python3
"""vJunos-switch VLAN 成员语法探针：vlan-members 为何 syntax error。

用 CLI `?` 帮助 + 候选语法逐个试投，确认真实语法后 rollback 清场。
"""
import os
import sys
import time

from netmiko import ConnectHandler

HOST = "127.0.0.1"
SW1_PORT = 5006

OUTDIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out",
                      f"run-{time.strftime('%Y%m%d-%H%M%S')}-vjunos-vlan-probe")
os.makedirs(OUTDIR, exist_ok=True)


def main():
    conn = ConnectHandler(
        device_type="juniper_junos_telnet",
        host=HOST, port=SW1_PORT,
        username="root", password="admin@123",
        timeout=60,
        session_log=os.path.join(OUTDIR, "session-SW1.log"),
    )
    prompt = conn.find_prompt()
    if prompt.strip().endswith("#"):
        conn.send_command_timing("rollback 0", read_timeout=30)
        conn.send_command_timing("exit", read_timeout=30)
    conn.config_mode()

    # 进入 edit 上下文
    ctx = "edit interfaces ge-0/0/1 unit 0 family ethernet-switching"
    out = conn.send_command_timing(ctx, read_timeout=30)
    print(f"[ctx] {ctx}\n{out}\n{'-' * 60}")

    # 1) CLI 帮助：set vlan-members ?
    for probe in ["set vlan-members ?",
                  "set vlan-members all",
                  "set vlan-members 10-20",
                  "set vlan-members [ 10 20 ]"]:
        out = conn.send_command_timing(probe, read_timeout=30)
        marker = "SYNTAX-ERROR" if "syntax error" in out.lower() else "ok?"
        print(f"[probe] {probe!r} -> {marker}\n{out}\n{'-' * 60}")

    # 2) 父级视角：在 unit 0 层问 set vlan-members ? 是否存在该节点
    conn.send_command_timing("up", read_timeout=30)
    out = conn.send_command_timing("set vlan-members ?", read_timeout=30)
    print(f"[probe@unit0] set vlan-members ?\n{out}\n{'-' * 60}")

    # 3) 非 ELS 候选：vlan members（老 EX 语法）
    conn.send_command_timing("edit family ethernet-switching", read_timeout=30)
    out = conn.send_command_timing("set vlan members 10", read_timeout=30)
    marker = "SYNTAX-ERROR" if "syntax error" in out.lower() else "ok?"
    print(f"[probe] set vlan members 10 -> {marker}\n{out}\n{'-' * 60}")

    # 清场
    conn.send_command_timing("rollback 0", read_timeout=30)
    conn.send_command_timing("exit", read_timeout=30)
    print(f"[done] prompt={conn.find_prompt().strip()}")
    conn.disconnect()


if __name__ == "__main__":
    sys.exit(main())

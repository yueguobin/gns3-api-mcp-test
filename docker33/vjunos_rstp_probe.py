#!/usr/bin/env python3
"""vJunos-switch RSTP 探针：set protocols rstp 的原始响应 + show | compare。"""
import os
import sys
import time

from netmiko import ConnectHandler

OUTDIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out",
                      f"run-{time.strftime('%Y%m%d-%H%M%S')}-vjunos-rstp-probe")
os.makedirs(OUTDIR, exist_ok=True)

for name, port in [("SW1", 5006), ("SW2", 5005)]:
    print("=" * 72)
    print(f"[{name}]")
    conn = ConnectHandler(
        device_type="juniper_junos_telnet",
        host="127.0.0.1", port=port,
        username="root", password="admin@123",
        timeout=60,
        session_log=os.path.join(OUTDIR, f"session-{name}.log"),
    )
    prompt = conn.find_prompt()
    if prompt.strip().endswith("#"):
        conn.send_command_timing("rollback 0", read_timeout=30)
        conn.send_command_timing("exit", read_timeout=30)
    conn.config_mode()
    out = conn.send_command_timing("set protocols rstp", read_timeout=30)
    print(f"[set protocols rstp]\n{out}\n{'-' * 60}")
    out = conn.send_command_timing("show protocols rstp", read_timeout=30)
    print(f"[show protocols rstp]\n{out}\n{'-' * 60}")
    out = conn.send_command_timing("show | compare", read_timeout=30)
    print(f"[show | compare]\n{out}\n{'-' * 60}")
    conn.send_command_timing("rollback 0", read_timeout=30)
    conn.send_command_timing("exit", read_timeout=30)
    conn.disconnect()
print("[done]")

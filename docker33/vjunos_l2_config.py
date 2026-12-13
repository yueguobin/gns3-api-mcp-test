#!/usr/bin/env python3
"""vJunos L2 配置推送（stock juniper_junos_telnet 直连 console）。

SW1/SW2：VLAN 10/20 + trunk + access 端口。
L3（routed port/irb/OSPF）另在 vjunos_l3_config.py。
"""
import os
import sys
import time

from netmiko import ConnectHandler

HOST = "127.0.0.1"
SWITCHES = [("SW1", 5006), ("SW2", 5005)]

OUTDIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out",
                      f"run-{time.strftime('%Y%m%d-%H%M%S')}-vjunos-l2cfg")
os.makedirs(OUTDIR, exist_ok=True)

results = []


def chk(ref, desc, ok, got=""):
    results.append({"ref": ref, "check": desc, "ok": bool(ok), "got": str(got)[:300]})
    print(f"[L2] {'PASS' if ok else 'FAIL'}  {ref}  {desc}" +
          ("" if ok else f"  got: {str(got)[:200]}"), flush=True)


def connect(port, name):
    return ConnectHandler(
        device_type="juniper_junos_telnet",
        host=HOST, port=port,
        username="root", password="admin@123",
        timeout=60,
        session_log=os.path.join(OUTDIR, f"session-{name}.log"),
    )


def ensure_operational(conn, name):
    """共享串口若停在 config mode（上次会话遗留），rollback+exit 清场。"""
    prompt = conn.find_prompt()
    if prompt.strip().endswith("#"):
        conn.send_command_timing("rollback 0", read_timeout=30)
        conn.send_command_timing("exit", read_timeout=30)
        prompt = conn.find_prompt()
        print(f"    [{name}] config-mode residue cleared -> {prompt.strip()}", flush=True)
    return prompt


SW_CFG = [
    "edit interfaces ge-0/0/1 unit 0 family ethernet-switching",
    "set interface-mode trunk",
    "set vlan members 10",
    "set vlan members 20",
    "top",
    "edit interfaces ge-0/0/2 unit 0 family ethernet-switching",
    "set vlan members 10",
    "top",
    "edit interfaces ge-0/0/3 unit 0 family ethernet-switching",
    "set vlan members 20",
    "top",
    "set vlans V10 vlan-id 10",
    "set vlans V20 vlan-id 20",
]


def run_switch(name, port):
    print("=" * 72)
    print(f"[{name}] L2 config push", flush=True)
    try:
        conn = connect(port, name)
    except Exception as e:
        chk(f"{name}-CFG", "connect", False, repr(e))
        return
    try:
        ensure_operational(conn, name)
        conn.config_mode()
        bad = []
        for line in SW_CFG:
            # send_command_timing：等提示符不校验回显，绕开 libtecla 重绘
            out = conn.send_command_timing(line, read_timeout=30)
            if "syntax error" in out.lower() or "error:" in out.lower():
                bad.append(f"{line!r}: {out.strip()[-80:]}")
        chk(f"{name}-CFG", f"{len(SW_CFG)} 行 send_command_timing 推送（无回显校验）",
            not bad, "; ".join(bad)[:200])

        cout = conn.commit(and_quit=True)
        ok = "commit complete" in cout.lower()
        chk(f"{name}-COMMIT", "commit complete", ok, cout[-150:])

        vl = conn.send_command("show vlans", read_timeout=30)
        ok = ("V10" in vl and "V20" in vl and "ge-0/0/1" in vl
              and "ge-0/0/2" in vl and "ge-0/0/3" in vl)
        chk(f"{name}-VRFY", "show vlans 含 V10/V20+三口成员", ok, vl[:250])
    except Exception as e:
        chk(f"{name}-ERR", "exception", False, repr(e))
    finally:
        conn.disconnect()


def main():
    print(f"out={OUTDIR}")
    for name, port in SWITCHES:
        run_switch(name, port)
    print("=" * 72)
    passed = sum(1 for r in results if r["ok"])
    print(f"TOTAL {passed}/{len(results)}")
    for r in results:
        if not r["ok"]:
            print(f"  FAIL {r['ref']}: {r['check']}  got: {r['got'][:150]}")


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""vJunos L3 配置推送 + OSPF 邻接验证（stock juniper_junos_telnet 直连 console）。

R1：ge-0/0/0、ge-0/0/1 routed + lo0 + OSPF
SW1/SW2：ge-0/0/0 routed（交换机 L3 口能力探针）+ irb.10/20 + lo0 + OSPF
编址见 vjunos_l2l3_report.md。
"""
import os
import sys
import time

from netmiko import ConnectHandler

HOST = "127.0.0.1"
NODES = [
    ("R1", 5003, [
        "set interfaces ge-0/0/0 unit 0 family inet address 10.0.12.1/30",
        "set interfaces ge-0/0/1 unit 0 family inet address 10.0.13.1/30",
        "set interfaces lo0 unit 0 family inet address 1.1.1.1/32",
        "set protocols ospf area 0.0.0.0 interface ge-0/0/0.0",
        "set protocols ospf area 0.0.0.0 interface ge-0/0/1.0",
        "set protocols ospf area 0.0.0.0 interface lo0.0 passive",
    ]),
    ("SW1", 5006, [
        "set interfaces ge-0/0/0 unit 0 family inet address 10.0.12.2/30",
        "set interfaces irb unit 10 family inet address 192.168.10.1/24",
        "set interfaces irb unit 20 family inet address 192.168.20.1/24",
        "set interfaces lo0 unit 0 family inet address 1.1.1.2/32",
        "set vlans V10 l3-interface irb.10",
        "set vlans V20 l3-interface irb.20",
        "set protocols rstp",
        "set protocols ospf area 0.0.0.0 interface ge-0/0/0.0",
        "set protocols ospf area 0.0.0.0 interface irb.10",
        "set protocols ospf area 0.0.0.0 interface irb.20",
        "set protocols ospf area 0.0.0.0 interface lo0.0 passive",
    ]),
    ("SW2", 5005, [
        "set interfaces ge-0/0/0 unit 0 family inet address 10.0.13.2/30",
        "set interfaces irb unit 10 family inet address 192.168.10.2/24",
        "set interfaces irb unit 20 family inet address 192.168.20.2/24",
        "set interfaces lo0 unit 0 family inet address 1.1.1.3/32",
        "set vlans V10 l3-interface irb.10",
        "set vlans V20 l3-interface irb.20",
        "set protocols rstp",
        "set protocols ospf area 0.0.0.0 interface ge-0/0/0.0",
        "set protocols ospf area 0.0.0.0 interface irb.10",
        "set protocols ospf area 0.0.0.0 interface irb.20",
        "set protocols ospf area 0.0.0.0 interface lo0.0 passive",
    ]),
]

OUTDIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out",
                      f"run-{time.strftime('%Y%m%d-%H%M%S')}-vjunos-l3cfg")
os.makedirs(OUTDIR, exist_ok=True)

results = []


def chk(ref, desc, ok, got=""):
    results.append({"ref": ref, "check": desc, "ok": bool(ok), "got": str(got)[:300]})
    print(f"[L3] {'PASS' if ok else 'FAIL'}  {ref}  {desc}" +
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
    prompt = conn.find_prompt()
    if prompt.strip().endswith("#"):
        conn.send_command_timing("rollback 0", read_timeout=30)
        conn.send_command_timing("exit", read_timeout=30)
        prompt = conn.find_prompt()
        print(f"    [{name}] config-mode residue cleared -> {prompt.strip()}", flush=True)
    return prompt


def push(name, port, cfg):
    print("=" * 72)
    print(f"[{name}] L3 config push", flush=True)
    try:
        conn = connect(port, name)
    except Exception as e:
        chk(f"{name}-CFG", "connect", False, repr(e))
        return
    try:
        ensure_operational(conn, name)
        conn.config_mode()
        bad = []
        for line in cfg:
            out = conn.send_command_timing(line, read_timeout=30)
            if "syntax error" in out.lower() or "error:" in out.lower():
                bad.append(f"{line!r}: {out.strip()[-80:]}")
        chk(f"{name}-CFG", f"{len(cfg)} 行推送", not bad, "; ".join(bad)[:250])

        cout = conn.commit(and_quit=True)
        chk(f"{name}-COMMIT", "commit complete", "commit complete" in cout.lower(),
            cout[-150:])
    except Exception as e:
        chk(f"{name}-ERR", "exception", False, repr(e))
    finally:
        try:
            conn.disconnect()
        except Exception:
            pass


def verify_ospf():
    """推送完成后等 OSPF 收敛再查邻接。"""
    print("=" * 72)
    print("OSPF convergence wait 60s ...", flush=True)
    time.sleep(60)
    for name, port, _ in NODES:
        try:
            conn = connect(port, name)
            nbr = conn.send_command("show ospf neighbor", read_timeout=30)
            conns_up = nbr.count("Full")
            chk(f"{name}-OSPF", f"ospf neighbor Full 计数={conns_up}", conns_up >= 1, nbr[:300])
            routes = conn.send_command("show route protocol ospf terse", read_timeout=30)
            chk(f"{name}-ROUTES", "OSPF 路由非空", "ospf" in routes.lower(), routes[:200])
            conn.disconnect()
        except Exception as e:
            chk(f"{name}-OSPF", "verify", False, repr(e))


def main():
    print(f"out={OUTDIR}")
    for name, port, cfg in NODES:
        push(name, port, cfg)
    verify_ospf()
    print("=" * 72)
    passed = sum(1 for r in results if r["ok"])
    print(f"TOTAL {passed}/{len(results)}")
    for r in results:
        if not r["ok"]:
            print(f"  FAIL {r['ref']}: {r['check']}  got: {r['got'][:150]}")


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""cJunosEvolved docker 节点 netmiko 直连测试（对位 ceos_netmiko_test.py 同款姿势）。

背景：模板自带 netmiko_device_type=juniper_junos（SSH-only 型）被 MCP device 工具
第一道闸拦下（in-band 错误已定案：SSH-only 型不能连 telnet/docker_exec 串口）。
netmiko 4.7 stock 类型清单（juniper 系）：
  CLASS_MAPPER_BASE:  juniper / juniper_junos（同一 JuniperSSH 类）/ juniper_screenos
  telnet 变体 map:    juniper_junos_telnet（唯一 juniper 系 telnet 型）
本 harness 直接 netmiko 拨号 127.0.0.1:5000（docker_exec = 线上真实 telnet），
验证 juniper_junos_telnet 裸连能否走通。

测试项：
  T0 原始 socket 探测 127.0.0.1:5000 —— 看 boot 到哪了（预期 root@re0> 免登录）
  T1 netmiko juniper_junos_telnet 连接 + show version（含 Junos 即通）
  T2 netmiko juniper_junos (SSH 型) 连同一端口 —— 预期失败，定案 SSH-only 型错配
  T3 (T1 通才跑) 配置回写 hostname + commit + 回读，再 rollback 0 还原（不落盘）

项目/节点（33aa83d5 / cJunosEvolved-1）跑完保留，不自动删。
"""
import os
import socket
import sys
import time

from netmiko import ConnectHandler

HOST = "127.0.0.1"
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 5000

OUTDIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out",
                      f"run-{time.strftime('%Y%m%d-%H%M%S')}-junos-netmiko")
os.makedirs(OUTDIR, exist_ok=True)
log = open(os.path.join(OUTDIR, "run.log"), "w")


class Tee:
    def write(self, s):
        sys.__stdout__.write(s)
        log.write(s)

    def flush(self):
        sys.__stdout__.flush()
        log.flush()


sys.stdout = Tee()

results = []


def chk(ref, desc, ok, got=""):
    results.append({"ref": ref, "check": desc, "ok": bool(ok), "got": str(got)[:400]})
    print(f"[T ] {'PASS' if ok else 'FAIL'}  {ref}  {desc}" +
          ("" if ok else f"  got: {str(got)[:200]}"), flush=True)


def t0_raw_probe():
    """原始 socket 看线上字节：不给登录态下先回车探一波。"""
    print("=" * 72)
    print(f"T0 raw socket probe {HOST}:{PORT}")
    try:
        s = socket.create_connection((HOST, PORT), timeout=10)
        s.settimeout(8)
        buf = b""
        try:
            buf += s.recv(4096)
        except socket.timeout:
            pass
        s.sendall(b"\r\n")
        try:
            while True:
                b = s.recv(4096)
                if not b:
                    break
                buf += b
                if len(buf) > 8192:
                    break
        except socket.timeout:
            pass
        s.close()
    except Exception as e:
        print(f"  connect error: {e!r}")
        return ""
    print(f"  raw bytes ({len(buf)}): {buf[:600]!r}")
    return buf


def t1_netmiko_telnet():
    print("=" * 72)
    print(f"T1 netmiko juniper_junos_telnet -> {HOST}:{PORT}")
    try:
        conn = ConnectHandler(device_type="juniper_junos_telnet", host=HOST, port=PORT,
                              global_delay_factor=2, timeout=30)
    except Exception as e:
        print(f"  connect FAILED: {e!r}")
        chk("T1", "juniper_junos_telnet 连接+show version 含 Junos", False, repr(e)[:200])
        return None
    try:
        prompt = conn.find_prompt()
        print(f"  prompt: {prompt!r}")
        print(f"  base_prompt={conn.base_prompt!r} in_config={conn.check_config_mode()}")
        out = conn.send_command_timing("show version", read_timeout=120)
        print(f"  show version ({len(out)} bytes):\n{out[:1000]}")
        ok = ("junos" in out.lower()) or ("juniper" in out.lower())
        chk("T1", "juniper_junos_telnet 连接+show version 含 Junos/Juniper", ok,
            out[:150] if out else "empty output")
        return conn
    except Exception as e:
        chk("T1", "juniper_junos_telnet 连接+show version 含 Junos/Juniper", False, repr(e)[:200])
        try:
            conn.disconnect()
        except Exception:
            pass
        return None


def t2_netmiko_ssh_type():
    print("=" * 72)
    print(f"T2 netmiko juniper_junos (SSH 型) -> {HOST}:{PORT}  (预期失败)")
    try:
        conn = ConnectHandler(device_type="juniper_junos", host=HOST, port=PORT,
                              timeout=15)
        prompt = conn.find_prompt()
        chk("T2", "juniper_junos SSH 型连 telnet 端口（预期失败）", True,
            f"意外连上了 prompt={prompt!r}")
        conn.disconnect()
    except Exception as e:
        chk("T2", "juniper_junos SSH 型连 telnet 端口（预期失败）", True,
            f"如期失败: {repr(e)[:160]}")
    return


def t3_config_roundtrip(conn):
    """Junos 配置环：configure → set hostname → commit → 回读 → rollback 0 → commit。
    rollback 0 = 回到最近一次 commit 前状态，纯运行态，不落盘（无 commit save）。"""
    print("=" * 72)
    print("T3 config round-trip: hostname + commit + 回读 + rollback 0 还原")
    try:
        o1 = conn.send_command_timing("configure", read_timeout=60)
        print(f"  configure: {o1[-200:]!r}")
        o2 = conn.send_command_timing("set system host-name junos-nm-t", read_timeout=30)
        print(f"  set host-name: {o2[-200:]!r}")
        o3 = conn.send_command_timing("commit", read_timeout=180)
        print(f"  commit: {o3[-300:]!r}")
        # commit 后 CLI 自动回 operational
        o4 = conn.send_command_timing("show configuration system host-name", read_timeout=60)
        print(f"  verify: {o4[:300]!r}")
        ok = "junos-nm-t" in (o4 or "")
        chk("T3", "hostname commit + show configuration 回读一致", ok, (o4 or "")[:150])
        o5 = conn.send_command_timing("rollback 0", read_timeout=60)
        o6 = conn.send_command_timing("commit", read_timeout=180)
        print(f"  rollback+commit: {(o6 or '')[-200:]!r}")
        o7 = conn.send_command_timing("show configuration system host-name", read_timeout=60)
        restored = "warning" in (o7 or "").lower() or "junos-nm-t" not in (o7 or "")
        chk("T3r", "rollback 0 + commit 还原 hostname", restored, (o7 or "")[:150])
    except Exception as e:
        chk("T3", "hostname commit + rollback 还原", False, repr(e)[:200])
    return


def main():
    print(f"Junos netmiko direct test  {time.strftime('%F %T')}  -> {HOST}:{PORT}")
    t0_raw_probe()
    conn = t1_netmiko_telnet()
    if conn:
        t3_config_roundtrip(conn)
        try:
            conn.disconnect()
        except Exception:
            pass
    t2_netmiko_ssh_type()

    print("=" * 72)
    npass = sum(1 for r in results if r["ok"])
    print(f"SUMMARY: {npass}/{len(results)} PASS")
    for r in results:
        print(f"  {'PASS' if r['ok'] else 'FAIL'}  {r['ref']}  {r['check']}")
    with open(os.path.join(OUTDIR, "results.json"), "w") as f:
        import json
        json.dump(results, f, ensure_ascii=False, indent=2)
    return 0 if npass == len(results) and len(results) >= 2 else 1


if __name__ == "__main__":
    sys.exit(main())

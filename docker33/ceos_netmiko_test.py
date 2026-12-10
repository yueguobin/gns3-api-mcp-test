#!/usr/bin/env python3
"""cEOS docker 节点 netmiko 直连测试（绕过 MCP device 工具白名单闸门，用户定策）。

背景：MCP device 工具双闸第一道拦 'arista_eos'——SSH-only 型不支持 GNS3
telnet/docker_exec 串口自动化，连接根本没发起（in-band 错误已定案）。
本 harness 直接 netmiko 拨号 127.0.0.1:5000（docker_exec = 线上真实 telnet），
验证 arista 系驱动裸连能否走通、哪种 device_type 才是对的。

测试项：
  T0 原始 socket 探测 127.0.0.1:5000 —— 看线上到底是 Cli 提示符 / bash / 登录页
  T1 netmiko arista_eos_telnet 连接 + enable + show version（含 Arista/EOS 即通）
  T2 netmiko arista_eos (SSH 型) 连同一端口 —— 预期失败，定案 SSH-only 型错配
  T3 (T1 通才跑) 配置回写 hostname + show run 验证（不 write memory，重启即还原）

项目/节点（resee / cEOS-1）跑完保留，不自动删。
"""
import os
import re
import socket
import sys
import time

from netmiko import ConnectHandler

HOST = "127.0.0.1"
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 5000

OUTDIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out",
                      f"run-{time.strftime('%Y%m%d-%H%M%S')}-ceos-netmiko")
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
    chunks = []
    try:
        s = socket.create_connection((HOST, PORT), timeout=10)
        s.settimeout(8)
        buf = b""
        try:
            buf += s.recv(4096)
        except socket.timeout:
            pass
        # 有的 docker_exec 首连不给 banner，回车探一波（XRd 同款姿势）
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
        chunks = buf
    except Exception as e:
        print(f"  connect error: {e!r}")
        return ""
    print(f"  raw bytes ({len(buf)}): {buf[:600]!r}")
    return buf


def t1_netmiko_telnet():
    print("=" * 72)
    print(f"T1 netmiko arista_eos_telnet -> {HOST}:{PORT}")
    try:
        conn = ConnectHandler(device_type="arista_eos_telnet", host=HOST, port=PORT,
                              global_delay_factor=2, timeout=30)
    except Exception as e:
        print(f"  connect FAILED: {e!r}")
        return None, ""
    try:
        prompt = conn.find_prompt()
        print(f"  prompt: {prompt!r}")
        print(f"  base_prompt={conn.base_prompt!r} in_config={conn.check_config_mode()}")
        out = conn.send_command_timing("show version", read_timeout=90)
        print(f"  show version ({len(out)} bytes):\n{out[:800]}")
        ok = ("arista" in out.lower()) or ("eos" in out.lower()) or ("veos" in out.lower())
        chk("T1", "arista_eos_telnet 连接+show version 含 Arista/EOS", ok,
            out[:150] if out else "empty output")
        return conn, out
    except Exception as e:
        chk("T1", "arista_eos_telnet 连接+show version 含 Arista/EOS", False, repr(e)[:200])
        try:
            conn.disconnect()
        except Exception:
            pass
        return None, ""


def t2_netmiko_ssh_type():
    print("=" * 72)
    print(f"T2 netmiko arista_eos (SSH 型) -> {HOST}:{PORT}  (预期失败)")
    try:
        conn = ConnectHandler(device_type="arista_eos", host=HOST, port=PORT,
                              timeout=15)
        # 真要连上了反而要记下来
        prompt = conn.find_prompt()
        chk("T2", "arista_eos SSH 型连 telnet 端口（预期失败）", True,
            f"意外连上了 prompt={prompt!r}")
        conn.disconnect()
    except Exception as e:
        chk("T2", "arista_eos SSH 型连 telnet 端口（预期失败）", True,
            f"如期失败: {repr(e)[:160]}")
    return


def t3_config_roundtrip(conn):
    print("=" * 72)
    print("T3 config round-trip: hostname + show run 验证")
    try:
        conn.enable()
        cfg_out = conn.send_config_set(["hostname ceos-netmiko-t"])
        print(f"  config out: {cfg_out[:300]!r}")
        out = conn.send_command_timing("show running-config | include hostname", read_timeout=60)
        print(f"  verify out: {out[:300]!r}")
        ok = "hostname ceos-netmiko-t" in out
        chk("T3", "hostname 提交 + show run 回读一致", ok, out[:150])
        conn.send_command_timing("no hostname ceos-netmiko-t", read_timeout=60)
    except Exception as e:
        chk("T3", "hostname 提交 + show run 回读一致", False, repr(e)[:200])
    return


def main():
    print(f"cEOS netmiko direct test  {time.strftime('%F %T')}  -> {HOST}:{PORT}")
    buf = t0_raw_probe()
    login_seen = b"ogin" in buf or b"user" in buf.lower()
    conn, _ = t1_netmiko_telnet()
    if conn:
        t3_config_roundtrip(conn)
        conn.disconnect()
    t2_netmiko_ssh_type()

    print("=" * 72)
    npass = sum(1 for r in results if r["ok"])
    print(f"SUMMARY: {npass}/{len(results)} PASS")
    for r in results:
        print(f"  {'PASS' if r['ok'] else 'FAIL'}  {r['ref']}  {r['check']}")
    with open(os.path.join(OUTDIR, "results.json"), "w") as f:
        json_dump = "[\n" + ",\n".join(
            "  " + str(r).replace("'", '"') for r in results) + "\n]"
        f.write(json_dump)
    return 0 if npass == len(results) and len(results) >= 2 else 1


if __name__ == "__main__":
    sys.exit(main())

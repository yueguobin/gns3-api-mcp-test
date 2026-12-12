#!/usr/bin/env python3
"""cJunosEvolved 自定义驱动 gns3_junos_telnet 实机测试（对位 junos_netmiko_test.py）。

背景：stock juniper_junos_telnet 首连（bootstrap 免登录态）能通，但会话退出后
console 落回 FreeBSD getty（re0 login:），netmiko 通用 telnet_login 无法区分
全新 Password 提示与被拒（getty 不回显），认证流死循环。gns3_junos_telnet
（GNS3JuniperTelnet(JuniperBase)）用显式状态机走两阶段 console：
  路径A bootstrap: 直连即 root@*>/admin@*> 提示符，免凭证
  路径B getty:     login: -> Password: -> CLI（需节点凭证；root 被 securetty
                   拒在 docker_exec pty 上，须用 admin 等非 root 账户）

测试项：
  T1 路径A：无凭证连接 + show version（console 处于已登录态时即通）
  T2 路径B：T1 cleanup 退出后 console 回 getty，带 admin 凭证连接自动登录
  T3 (T2 通才跑) 配置环：configure -> set host-name -> commit -> run show 回读 ->
     delete host-name -> commit 还原（不落盘）
     注：`show configuration ...` 是 operational 命令，config 模式下要用
     `run show ...`；还原用 delete（rollback 0 只是回到最近一次 commit）。

项目/节点（33aa83d5 / cJunosEvolved-1）跑完保留，不自动删。
"""
import os
import socket
import sys
import time

from netmiko import ConnectHandler

# 注册 gns3_junos_telnet（本地独立模块，导入即自动注册到 netmiko；
# 测试通过后可整体搬运进 gns3-server custom_netmiko 包）
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import junos_telnet  # noqa: F401,E402

HOST = "127.0.0.1"
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 5000
USERNAME = os.environ.get("JUNOS_USER", "admin")
PASSWORD = os.environ.get("JUNOS_PASS", "admin@123")

OUTDIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out",
                      f"run-{time.strftime('%Y%m%d-%H%M%S')}-junos-custom")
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


def t1_bootstrap_path():
    print("=" * 72)
    print("T1 gns3_junos_telnet 无凭证（bootstrap/已登录态）")
    try:
        conn = ConnectHandler(device_type="gns3_junos_telnet", host=HOST, port=PORT,
                              global_delay_factor=2, timeout=60)
        prompt = conn.find_prompt()
        print(f"  prompt: {prompt!r}")
        out = conn.send_command("show version", read_timeout=120, use_textfsm=False)
        print(f"  show version ({len(out)} bytes): {out[:300]!r}")
        ok = ("junos" in out.lower()) and (prompt is not None)
        chk("T1", "无凭证连接+show version 含 Junos", ok, out[:150] if out else "empty")
        return conn
    except Exception as e:
        chk("T1", "无凭证连接+show version 含 Junos", False, repr(e)[:250])
        return None


def t2_getty_path():
    print("=" * 72)
    print(f"T2 gns3_junos_telnet 带 {USERNAME} 凭证（getty re0 login: 状态）")
    try:
        conn = ConnectHandler(device_type="gns3_junos_telnet", host=HOST, port=PORT,
                              username=USERNAME, password=PASSWORD,
                              global_delay_factor=2, timeout=90)
        prompt = conn.find_prompt()
        print(f"  prompt: {prompt!r}")
        out = conn.send_command("show version", read_timeout=120, use_textfsm=False)
        print(f"  show version ({len(out)} bytes): {out[:300]!r}")
        ok = ("junos" in out.lower()) and (prompt is not None)
        chk("T2", "getty 凭证自动登录+show version 含 Junos", ok, out[:150] if out else "empty")
        return conn
    except Exception as e:
        chk("T2", "getty 凭证自动登录+show version 含 Junos", False, repr(e)[:250])
        return None


def t3_config_roundtrip(conn):
    """配置环：configure -> set hostname -> commit -> run show 回读 ->
    delete host-name -> commit 还原。
    回读用 `run show ...`（config 模式下合法）；校验锚定配置行
    `host-name X;`，避免 prompt echo 假阳性。"""
    print("=" * 72)
    print("T3 config round-trip: hostname + commit + run show 回读 + delete 还原")
    try:
        o1 = conn.send_command_timing("configure", read_timeout=60)
        print(f"  configure: {o1[-150:]!r}")
        o2 = conn.send_command_timing("set system host-name junos-custom-t", read_timeout=30)
        print(f"  set host-name: {o2[-150:]!r}")
        o3 = conn.send_command_timing("commit", read_timeout=180)
        print(f"  commit: {o3[-250:]!r}")
        o4 = conn.send_command_timing("run show configuration system host-name", read_timeout=60)
        print(f"  verify: {o4[:250]!r}")
        ok = "host-name junos-custom-t;" in (o4 or "")
        chk("T3", "hostname commit + run show configuration 回读一致", ok, (o4 or "")[:150])
        o5 = conn.send_command_timing("delete system host-name", read_timeout=30)
        o6 = conn.send_command_timing("commit", read_timeout=180)
        print(f"  delete+commit: {(o6 or '')[-250:]!r}")
        o7 = conn.send_command_timing("run show configuration system host-name", read_timeout=60)
        print(f"  restore verify: {o7[:250]!r}")
        restored = "host-name junos-custom-t;" not in (o7 or "")
        chk("T3r", "delete host-name + commit 还原 hostname", restored, (o7 or "")[:150])
    except Exception as e:
        chk("T3", "hostname commit + delete 还原", False, repr(e)[:250])
    return


def main():
    print(f"Junos custom driver test  {time.strftime('%F %T')}  -> {HOST}:{PORT}")
    conn1 = t1_bootstrap_path()
    if conn1:
        try:
            conn1.disconnect()  # cleanup 发 exit，console 落回 getty
        except Exception:
            pass
    time.sleep(3)
    conn2 = t2_getty_path()
    if conn2:
        t3_config_roundtrip(conn2)
        try:
            conn2.disconnect()
        except Exception:
            pass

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

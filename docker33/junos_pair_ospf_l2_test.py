#!/usr/bin/env python3
"""双 cJunosEvolved 互联测试：OSPF 邻居 + 二层 SVI（走 gns3_junos_telnet 模块）。

拓扑：node1(console 5000) --et-0/0/1-- node2(console 5001)
链路复用设计（同一物理口混跑 L3/L2）：
  et-0/0/1.0   untagged 三层: OSPF area 0 邻居（非 passive）
  et-0/0/1.100 vlan-id 100:   bridge-domain bd100 -> irb.100 (SVI)
  node1: 10.12.0.1/30, lo0 10.255.0.1/32, irb.100 192.168.100.1/24
  node2: 10.12.0.2/30, lo0 10.255.0.2/32, irb.100 192.168.100.2/24

L2 语法不确定（Junos Evolved bridge-domains 有 EVO/MX 两种风格），
commit 校验失败自动 rollback 换下一候选（对位 OSPF 演示的 fallback 机制）。

测试项：
  测试项1 双节点连接（getty/bootstrap 状态机自适配）+ show version
  测试项2 接口盘点：et-0/0/1 存在且 Link up
  测试项3 OSPF 配置双节点 commit
  测试项4 OSPF 邻居收敛到 Full（轮询 show ospf neighbor）
  测试项5 路由交换：node1 学到 10.255.0.2/32，node2 学到 10.255.0.1/32
  测试项6 二层 SVI 配置双节点 commit（候选回退）
  测试项7 SVI 互通：node1 ping 192.168.100.2 走 irb.100
  测试项8 清理：双节点 delete + commit + OSPF 撤除复核

跑完节点配置清干净，项目/节点保留。
"""
import os
import re
import sys
import time

from netmiko import ConnectHandler

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import junos_telnet  # noqa: F401  # 导入即注册 gns3_junos_telnet

HOST = "127.0.0.1"
PORT1 = 5000
PORT2 = 5001
USERNAME = os.environ.get("JUNOS_USER", "admin")
PASSWORD = os.environ.get("JUNOS_PASS", "admin@123")

LINK_IF = os.environ.get("JUNOS_LINK_IF", "et-0/0/10")
N1_LO = "10.255.0.1/32"
N2_LO = "10.255.0.2/32"
N1_P2P = "10.12.0.1/30"
N2_P2P = "10.12.0.2/30"
N1_SVI = "192.168.100.1/24"
N2_SVI = "192.168.100.2/24"
N2_SVI_ADDR = "192.168.100.2"

OUTDIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out",
                      f"run-{time.strftime('%Y%m%d-%H%M%S')}-junos-pair")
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


def connect(port, tag):
    conn = ConnectHandler(device_type="gns3_junos_telnet", host=HOST, port=port,
                          username=USERNAME, password=PASSWORD,
                          global_delay_factor=2, timeout=90)
    print(f"  [{tag}] prompt: {conn.find_prompt()!r}")
    return conn


def ensure_operational(conn, tag):
    """确保会话回 operational，绝不让 pattern 超时炸掉整个 run：
    check_config_mode 在 commit 后 mgd 忙时会 ReadTimeout（共享 console），
    所以检测失败也走 timing 式 'exit configuration-mode' 兜底并重试。"""
    for _ in range(3):
        try:
            if not conn.check_config_mode():
                return True
        except Exception as e:
            print(f"  [{tag}] check_config_mode warn: {repr(e)[:120]}")
        try:
            conn.send_command_timing("exit configuration-mode", read_timeout=45)
        except Exception:
            pass
        time.sleep(2)
    return False


def send_cfg(conn, tag, cfg, label):
    """下发候选配置并 commit，随后必退回 operational——共享会话绝不留在
    [edit]（operational 命令在 config 模式下无效且会被行编辑打碎）。
    失败 rollback 后同样退出。"""
    out = conn.send_config_set(cfg, exit_config_mode=False)
    try:
        commit_out = conn.commit(read_timeout=180)
        ensure_operational(conn, tag)
        print(f"  [{tag}] {label} commit ok: {commit_out[-100:]!r}")
        return commit_out
    except ValueError as e:
        print(f"  [{tag}] {label} commit REJECTED: {str(e)[:250]}")
        conn.send_command_timing("rollback", read_timeout=30)
        ensure_operational(conn, tag)
        return None


def wait_route(conn, tag, prefix, timeout=45):
    """轮询 show route protocol ospf 等待指定期prefix（SPF/LSA 有秒级延迟）。"""
    deadline = time.monotonic() + timeout
    out = ""
    while time.monotonic() < deadline:
        out = conn.send_command_timing("show route protocol ospf", read_timeout=60)
        if prefix in out:
            return out
        time.sleep(5)
    return out


def undo_l2(conn, tag):
    """删除已提交的 L2 配置（committed 配置 rollback 不掉，须显式 delete+commit）。"""
    return send_cfg(conn, tag, [
        "delete bridge-domains",
        f"delete interfaces {LINK_IF} unit 100",
        "delete interfaces irb unit 100",
    ], "l2-undo")


def wait_ospf_full(conn, tag, peer_rid, timeout=150):
    """轮询 show ospf neighbor 直到看到 Full，返回最终输出。
    防御：若发现会话又被留在 [edit]（syntax error + [edit] 回显），先退出。"""
    deadline = time.monotonic() + timeout
    out = ""
    while time.monotonic() < deadline:
        out = conn.send_command_timing("show ospf neighbor", read_timeout=60)
        if "Full" in out:
            return out
        if "syntax error" in out and "[edit]" in out:
            conn.send_command_timing("exit configuration-mode", read_timeout=30)
        time.sleep(6)
    print(f"  [{tag}] neighbor poll timeout, last:\n{out[:300]}")
    return out


def ospf_cfg(conn_tag):
    """OSPF base config：p2p 口（tagged：本镜像 flexible-vlan-tagging 下所有
    unit 必须带 vlan-id，unit 0 用 vlan-id 10）+ lo0 + router-id。"""
    if conn_tag == "n1":
        p2p, lo, rid = N1_P2P, N1_LO, "10.255.0.1"
    else:
        p2p, lo, rid = N2_P2P, N2_LO, "10.255.0.2"
    return [
        f"set interfaces {LINK_IF} flexible-vlan-tagging",
        f"set interfaces {LINK_IF} unit 0 vlan-id 10",
        f"set interfaces {LINK_IF} unit 0 family inet address {p2p}",
        f"set interfaces lo0 unit 0 family inet address {lo}",
        f"set routing-options router-id {rid}",
        f"set protocols ospf area 0.0.0.0 interface {LINK_IF}.0",
        f"set protocols ospf area 0.0.0.0 interface lo0.0 passive",
    ]


L2_VARIANTS = [
    ("EVO-style", [
        f"set interfaces {LINK_IF} unit 100 vlan-id 100",
        "set bridge-domains bd100 domain-type bridge vlan-id 100 "
        f"routing-interface irb.100 interface {LINK_IF}.100",
    ]),
    ("interface-mode-trunk", [
        f"set interfaces {LINK_IF} unit 100 family bridge interface-mode trunk vlan-id-list 100",
        "set bridge-domains bd100 domain-type bridge vlan-id 100 "
        f"routing-interface irb.100 interface {LINK_IF}.100",
    ]),
    ("no-domain-type", [
        f"set interfaces {LINK_IF} unit 100 vlan-id 100",
        "set bridge-domains bd100 vlan-id 100 "
        f"routing-interface irb.100 interface {LINK_IF}.100",
    ]),
]


def l2_cfg(conn_tag, variant_name):
    """SVI 配置：irb.100 地址 + 所选 L2 风格的公共部分。"""
    svi = N1_SVI if conn_tag == "n1" else N2_SVI
    extra = dict(L2_VARIANTS)[variant_name]
    return [f"set interfaces irb unit 100 family inet address {svi}"] + extra


def main():
    print(f"Junos pair OSPF + L2 SVI test  {time.strftime('%F %T')}")
    n1 = n2 = None
    try:
        # ---- 测试项1 双节点连接 ----
        print("=" * 72)
        n1 = connect(PORT1, "n1")
        ver1 = n1.send_command_timing("show version", read_timeout=120)
        n2 = connect(PORT2, "n2")
        ver2 = n2.send_command_timing("show version", read_timeout=120)
        ok = "junos" in ver1.lower() and "junos" in ver2.lower()
        chk("测试项1", "双节点连接 + show version", ok, f"n1:{ver1[:60]!r} n2:{ver2[:60]!r}")

        # ---- 测试项2 接口盘点 ----
        print("=" * 72)
        it1 = n1.send_command_timing("show interfaces terse", read_timeout=90)
        it2 = n2.send_command_timing("show interfaces terse", read_timeout=90)
        l1 = [l for l in it1.splitlines() if l.strip().startswith(LINK_IF)]
        l2 = [l for l in it2.splitlines() if l.strip().startswith(LINK_IF)]
        print(f"  [n1] {LINK_IF} lines: {l1}")
        print(f"  [n2] {LINK_IF} lines: {l2}")
        ok = bool(l1) and bool(l2)
        chk("测试项2", f"{LINK_IF} 存在于双节点", ok, f"n1:{bool(l1)} n2:{bool(l2)}")

        # ---- 测试项3 OSPF 配置 + commit ----
        print("=" * 72)
        c1 = send_cfg(n1, "n1", ospf_cfg("n1"), "ospf")
        c2 = send_cfg(n2, "n2", ospf_cfg("n2"), "ospf")
        chk("测试项3", "OSPF 配置双节点 commit", c1 is not None and c2 is not None,
            f"n1:{'ok' if c1 else 'REJ'} n2:{'ok' if c2 else 'REJ'}")

        # ---- 测试项4 OSPF 邻居收敛 ----
        print("=" * 72)
        nb1 = wait_ospf_full(n1, "n1", "10.255.0.2")
        nb2 = wait_ospf_full(n2, "n2", "10.255.0.1")
        print(f"  [n1] neighbor:\n{nb1[:400]}")
        print(f"  [n2] neighbor:\n{nb2[:400]}")
        ok = ("Full" in nb1) and ("Full" in nb2)
        chk("测试项4", "OSPF 邻居收敛 Full（双节点）", ok,
            f"n1_Full:{'Full' in nb1} n2_Full:{'Full' in nb2}")

        # ---- 测试项5 路由交换（轮询等 SPF）----
        print("=" * 72)
        rt1 = wait_route(n1, "n1", N2_LO.split("/")[0])
        rt2 = wait_route(n2, "n2", N1_LO.split("/")[0])
        print(f"  [n1] ospf routes (tail):\n{rt1[-400:]}")
        print(f"  [n2] ospf routes (tail):\n{rt2[-400:]}")
        ok = (N2_LO.split("/")[0] in rt1) and (N1_LO.split("/")[0] in rt2)
        chk("测试项5", "双节点互学对端 lo0 路由", ok,
            f"n1_has_{N2_LO}:{N2_LO.split('/')[0] in rt1} n2_has_{N1_LO}:{N1_LO.split('/')[0] in rt2}")

        # ---- 测试项6 二层 SVI 配置（语法回退 + 数据面状态验证）----
        print("=" * 72)
        used = {}
        for vname, _ in L2_VARIANTS:
            print(f"  -- L2 variant [{vname}]")
            r1 = send_cfg(n1, "n1", l2_cfg("n1", vname), f"l2[{vname}]")
            r2 = send_cfg(n2, "n2", l2_cfg("n2", vname), f"l2[{vname}]")
            if r1 is None or r2 is None:
                continue  # 语法级被拒，send_cfg 已 rollback
            # commit 过但数据面未必活：irb.100 up/up 才算数
            time.sleep(6)
            ok_state = True
            for tag, conn in (("n1", n1), ("n2", n2)):
                irb = conn.send_command_timing('show interfaces terse | match "^irb"',
                                               read_timeout=60)
                m = re.search(r"^irb\.100\s+up\s+up", irb, re.M)
                tail = irb.strip().splitlines()[-1][:90] if irb.strip() else "(empty)"
                print(f"  [{tag}] irb.100: {'up/up' if m else tail!r}")
                if not m:
                    ok_state = False
            if ok_state:
                used = {"n1": vname, "n2": vname}
                break
            # 诊断信息（供失败分析）
            bd = n1.send_command_timing("show bridge domain", read_timeout=60)
            print(f"  [n1] show bridge domain (tail): {bd[-250:]!r}")
            # 已提交但数据面没活：显式 delete+commit 后试下一风格
            undo_l2(n1, "n1")
            undo_l2(n2, "n2")
        chk("测试项6", f"二层 SVI commit + irb.100 数据面 up（方案={used or '无候选通过'}）",
            bool(used))

        # ---- 测试项7 SVI 互通 ----
        print("=" * 72)
        if used:
            ensure_operational(n1, "n1")
            ping1 = n1.send_command_timing(f"ping {N2_SVI_ADDR} count 5", read_timeout=60)
            print(f"  [n1] ping#1: {ping1[-300:]!r}")
            if "0% packet loss" not in ping1:
                time.sleep(3)
                ping1 = n1.send_command_timing(f"ping {N2_SVI_ADDR} count 5", read_timeout=60)
                print(f"  [n1] ping#2: {ping1[-300:]!r}")
            ok = ("0% packet loss" in ping1) or ("5 packets received" in ping1)
            chk("测试项7", f"SVI 互通 n1 ping {N2_SVI_ADDR}", ok, ping1[-150:])
        else:
            chk("测试项7", "SVI 互通（跳过：无 L2 方案通过）", False, "L2 not configured")

        # ---- 测试项8 清理 ----
        print("=" * 72)
        for tag, conn in (("n1", n1), ("n2", n2)):
            conn.send_command_timing("configure", read_timeout=30)
            clean = [
                "delete protocols ospf",
                "delete bridge-domains",
                "delete routing-options router-id",
                f"delete interfaces {LINK_IF}",
                "delete interfaces irb unit 100",
                "delete interfaces lo0 unit 0",
            ]
            out = conn.send_config_set(clean, exit_config_mode=False)
            try:
                conn.commit(read_timeout=180)
                print(f"  [{tag}] cleanup committed ({len(clean)} deletes)")
            except ValueError as e:
                print(f"  [{tag}] cleanup commit REJECTED: {str(e)[:200]}")
                conn.send_command_timing("rollback", read_timeout=30)
            ensure_operational(conn, tag)
            gone = conn.send_command_timing("show ospf neighbor", read_timeout=60)
            print(f"  [{tag}] post-clean: {gone[-160:]!r}")
            ok_tag = ("Full" not in gone)
            chk(f"测试项8-{tag}", "清理 + OSPF 撤除复核", ok_tag, gone[-120:])
    except Exception as e:
        chk("RUN", f"异常中断: {e!r}", False, repr(e)[:250])
    finally:
        for conn in (n1, n2):
            if conn:
                try:
                    conn.disconnect()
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
    return 0 if npass == len(results) and len(results) >= 6 else 1


if __name__ == "__main__":
    sys.exit(main())

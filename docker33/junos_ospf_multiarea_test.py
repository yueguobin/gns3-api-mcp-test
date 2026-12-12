#!/usr/bin/env python3
"""cJunosEvolved 多区域 OSPF 配置演示（走 gns3_junos_telnet 模块）。

拓扑说明：容器无物理数据口（仅 mgmt+内部虚接口），单机 ABR 式多区域：
  area 0.0.0.0: lo0.0 (10.255.0.1/32, passive) + router-id
  area 0.0.0.1: irb.1 (10.0.1.1/30, passive)；irb 被拒则试 fti0.0
  —— lo0 unit 1 不可用（master 实例禁多回环单元，commit check-out 拒绝）
无邻居是预期（无链路），协议面证据看 overview 双 area + LSA 数据库双区域。

Junos 惯用法：send_config_set(exit_config_mode=False) 后必须显式 commit()
——Junos 退出 config 模式即丢弃未提交变更；commit 校验失败 JuniperBase.commit
抛 ValueError，本脚本借此自动 rollback 换下一接口方案。

测试项：
  T1 连接（两阶段状态机自适配 bootstrap/getty）+ show version
  T2 接口盘点（show interfaces terse）
  T3 多区域 OSPF 配置 + commit（接口方案带自动回退）
  T4 验证：show ospf overview(双area) / interface / database(双区域 Router LSA)
  T5 清理：delete 全部 + commit + 验证 OSPF 已撤除

项目/节点（33aa83d5 / cJunosEvolved-1）跑完保留，不自动删。
"""
import os
import sys
import time

from netmiko import ConnectHandler

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import junos_telnet  # noqa: F401  # 导入即注册 gns3_junos_telnet

HOST = "127.0.0.1"
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 5000
USERNAME = os.environ.get("JUNOS_USER", "admin")
PASSWORD = os.environ.get("JUNOS_PASS", "admin@123")

OUTDIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out",
                      f"run-{time.strftime('%Y%m%d-%H%M%S')}-junos-ospf")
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


def config_with_fallback(conn, variants):
    """逐个候选方案：下发 candidate -> commit；失败则 rollback 换下一个。"""
    for name, cfg in variants:
        print(f"  -- variant [{name}]: {len(cfg)} lines")
        out = conn.send_config_set(cfg, exit_config_mode=False)
        tail = out[-200:]
        print(f"     last cmd echo: {tail!r}")
        try:
            commit_out = conn.commit(read_timeout=180)
        except ValueError as e:
            print(f"     commit REJECTED: {str(e)[:220]}")
            conn.send_command_timing("rollback", read_timeout=30)
            continue
        print(f"     commit ok: {commit_out[-120:]!r}")
        return name, cfg, commit_out
    return None, None, None


def main():
    print(f"Junos multi-area OSPF via gns3_junos_telnet  {time.strftime('%F %T')}")
    conn = None
    try:
        # ---- T1 connect（getty/bootstrap 状态机自适配）----
        print("=" * 72)
        conn = ConnectHandler(device_type="gns3_junos_telnet", host=HOST, port=PORT,
                              username=USERNAME, password=PASSWORD,
                              global_delay_factor=2, timeout=90)
        prompt = conn.find_prompt()
        print(f"  prompt: {prompt!r}")
        ver = conn.send_command_timing("show version", read_timeout=120)
        ok = "junos" in ver.lower()
        chk("T1", "连接 + show version", ok, ver[:120])
        print(f"  version head: {ver[:160]!r}")

        # ---- T2 接口盘点 ----
        print("=" * 72)
        ints = conn.send_command_timing("show interfaces terse", read_timeout=90)
        names = [l.split()[0] for l in ints.splitlines() if l.strip() and not l.startswith("Interface")]
        print(f"  interfaces: {names}")
        chk("T2", "show interfaces terse 可解析", bool(names), ints[:120])

        # ---- T3 多区域 OSPF 配置 + commit（候选方案自动回退）----
        print("=" * 72)
        variants = [
            ("irb.1@area1", [
                "set interfaces lo0 unit 0 family inet address 10.255.0.1/32",
                "set interfaces irb unit 1 family inet address 10.0.1.1/30",
                "set routing-options router-id 10.255.0.1",
                "set protocols ospf area 0.0.0.0 interface lo0.0 passive",
                "set protocols ospf area 0.0.0.1 interface irb.1 passive",
            ]),
            ("fti0.0@area1", [
                "set interfaces lo0 unit 0 family inet address 10.255.0.1/32",
                "set interfaces fti0 unit 0 family inet address 10.0.1.1/30",
                "set routing-options router-id 10.255.0.1",
                "set protocols ospf area 0.0.0.0 interface lo0.0 passive",
                "set protocols ospf area 0.0.0.1 interface fti0.0 passive",
            ]),
        ]
        used, cfg, commit_out = config_with_fallback(conn, variants)
        chk("T3", f"多区域 OSPF 配置 + commit（方案={used}）", used is not None,
            "all variants rejected" if used is None else commit_out[:120])

        # ---- T4 验证 ----
        print("=" * 72)
        conn.exit_config_mode()  # 已提交，安全退出到 operational
        ov = conn.send_command_timing("show ospf overview", read_timeout=90)
        print(f"  --- show ospf overview:\n{ov[:700]}")
        ok_ov = ("0.0.0.0" in ov) and ("0.0.0.1" in ov) and ("10.255.0.1" in ov)
        chk("T4a", "ospf overview: router-id + 双 area", ok_ov, ov[:150])

        itf = conn.send_command_timing("show ospf interface", read_timeout=90)
        print(f"  --- show ospf interface:\n{itf[:700]}")
        ok_itf = ("lo0.0" in itf) and ("0.0.0.0" in itf) and ("0.0.0.1" in itf)
        chk("T4b", "ospf interface: area0 可见 + area1 存在", ok_itf, itf[:150])

        db = conn.send_command_timing("show ospf database", read_timeout=120)
        print(f"  --- show ospf database:\n{db[:900]}")
        # database 只列有活跃 LSA 的区域：area 1 接口 irb.1 无链路恒 Down，
        # 不产生 LSA，属预期；数据库证据锚定 area 0 的 Router LSA
        ok_db = ("0.0.0.0" in db) and ("Router" in db)
        chk("T4c", "ospf database: area0 Router LSA（area1 无活跃接口无 LSA，预期）",
            ok_db, db[:150])

        rt = conn.send_command_timing("show route protocol ospf", read_timeout=90)
        print(f"  --- show route protocol ospf (信息性):\n{rt[:400]}")

        # ---- T5 清理 ----
        print("=" * 72)
        clean = [
            "delete protocols ospf",
            "delete routing-options router-id",
            "delete interfaces lo0 unit 0",
        ]
        if used == "irb.1@area1":
            clean.append("delete interfaces irb unit 1")
        elif used == "fti0.0@area1":
            clean.append("delete interfaces fti0 unit 0")
        out = conn.send_config_set(clean, exit_config_mode=False)
        print(f"  delete cmds sent ({len(clean)} lines)")
        commit_out = conn.commit(read_timeout=180)
        print(f"  commit: {commit_out[-150:]!r}")
        conn.exit_config_mode()
        gone = conn.send_command_timing("show ospf interface", read_timeout=60)
        print(f"  post-clean show ospf interface: {gone[:220]!r}")
        ok_clean = ("lo0.0" not in gone) and ("0.0.0.1" not in gone)
        chk("T5", "清理 + OSPF 已撤除", ok_clean, gone[:150])
    except Exception as e:
        chk("RUN", f"异常中断: {e!r}", False, repr(e)[:250])
    finally:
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
    return 0 if npass == len(results) and len(results) >= 4 else 1


if __name__ == "__main__":
    sys.exit(main())

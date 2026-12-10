#!/usr/bin/env python3
"""cEOS-1 24 口测试——cEOS 侧配置（唯一 netmiko 环节，其余全 MCP，用户定策）。

拓扑（resee 项目，MCP 建）：cEOS-1 adapters=25（Ma1+Et1..Et24，顶层 adapters
PUT 会被静默丢弃——字段在 properties 子树，P07 契约），PC1..PC24 各挂 Et1..24。
- L2 组 Et1..12：access vlan 100+i（101..112）+ SVI Vlan(100+i)=10.(100+i).0.1/24
- L3 组 Et13..24：路由口 ip 10.j.0.1/24

本脚本只做 cEOS 配置 + cEOS 侧证据，VPCS 配置/测试走 MCP vpcs_config_set。
"""
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import matrix as M  # noqa: E402

from netmiko import ConnectHandler  # noqa: E402

PID = "fd44b16a-e70d-4f4c-bf18-b725626dea9e"
NODE = "14e1bfea-fe65-4e5e-95e9-51e069b3fd97"
READY_MAX = 300

OUTDIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out",
                      f"run-{time.strftime('%Y%m%d-%H%M%S')}-ceos-24if")
os.makedirs(OUTDIR, exist_ok=True)
log = open(os.path.join(OUTDIR, "ceos_config.log"), "w")


class Tee:
    def write(self, s):
        sys.__stdout__.write(s); log.write(s)
    def flush(self):
        sys.__stdout__.flush(); log.flush()


sys.stdout = Tee()

L2 = list(range(1, 13))    # Et1..Et12
L3 = list(range(13, 25))   # Et13..Et24


def build_config():
    cfg = []
    # L2: VLAN + access + SVI
    cfg.append(f"vlan {100+L2[0]}-{100+L2[-1]}")
    for i in L2:
        cfg += [f"interface Et{i}", "switchport mode access",
                f"switchport access vlan {100+i}"]
    for i in L2:
        cfg += [f"interface Vlan{100+i}", f"ip address 10.{100+i}.0.1/24"]
    # L3: routed ——【12-10 定案】cEOSLab 4.37 物理口默认 switchport，直接 ip
    # address 会落配置但被忽略（警告 "! IP configuration will be ignored while
    # interface EthernetX is not a routed port."，! 前缀躲过 % 错误过滤），必须
    # 先 no switchport 转 routed 口。
    for j in L3:
        cfg += [f"interface Et{j}", "no switchport", f"ip address 10.{j}.0.1/24"]
    cfg.append("end")
    return cfg


def wait_ready(port):
    end = time.time() + READY_MAX
    t0 = time.time()
    last = ""
    while time.time() < end:
        try:
            conn = ConnectHandler(device_type="arista_eos_telnet", host="127.0.0.1",
                                  port=port, global_delay_factor=2, timeout=30)
        except Exception:
            time.sleep(10); continue
        try:
            out = conn.send_command_timing("show version", delay_factor=3, read_timeout=60)
            last = out or ""
            if "cEOSLab" in last or "Arista" in last:
                print(f"CLI ready in {round(time.time()-t0)}s")
                return conn
        except Exception:
            pass
        finally:
            try: conn.disconnect()
            except Exception: pass
        time.sleep(10)
    print(f"TIMEOUT waiting CLI: {last[-200:]}")
    return None


def main():
    st, node = M.api("GET", f"/projects/{PID}/nodes/{NODE}")
    port = node.get("console")
    print(f"cEOS-1 console port: {port} (status={node.get('status')})")
    conn = wait_ready(port)
    if conn is None:
        return 1
    try: conn.disconnect()
    except Exception: pass
    # boot 未稳：Cli 会随 sysdb/agent 初始化重启拉死 exec 会话（25 口首启实测
    # show version 通后 5s sock 即 None）——静置后新连接，配置幂等可重试。
    print("boot settle 30s...")
    time.sleep(30)
    cfg = build_config()

    def push_and_verify(conn):
        conn.enable()
        print(f"pushing {len(cfg)} config lines...")
        out = conn.send_config_set(cfg, delay_factor=2)
        bad = [l for l in out.splitlines()
               if re.search(r"% (Invalid|Error|Ambiguous|Incomplete)", l)
               or "will be ignored" in l]
        print(f"config rejections: {bad or '零'}")
        time.sleep(5)   # 让 SVI/接口状态稳定
        ev = {}
        for cmd in ("show interfaces status",
                    "show ip interface brief",
                    "show vlan brief"):
            ev[cmd] = conn.send_command_timing(cmd, delay_factor=3, read_timeout=90)
            print(f"\n===== {cmd} =====\n{ev[cmd]}")
        stat = ev["show interfaces status"]
        conns = re.findall(r"^(Et\d+)\s+(?:\S+\s+)?connected", stat, re.M)
        l2_ok = [f"Et{i}" in conns for i in L2]
        l3_ok = [f"Et{j}" in conns for j in L3]
        ipb = ev["show ip interface brief"]
        svi_ok = all(re.search(rf"Vlan{100+i}\s+10\.{100+i}\.0\.1", ipb) for i in L2)
        l3ip_ok = all(re.search(rf"Ethernet{j}\s+10\.{j}\.0\.1", ipb) for j in L3)
        print(f"\nSUMMARY: connected Et1-12={sum(l2_ok)}/12 Et13-24={sum(l3_ok)}/12 "
              f"SVI={svi_ok} L3ip={l3ip_ok}")
        with open(os.path.join(OUTDIR, "ceos_evidence.txt"), "w") as f:
            for k, v in ev.items():
                f.write(f"\n===== {k} =====\n{v}\n")
        return (sum(l2_ok) == 12 and sum(l3_ok) == 12 and svi_ok and l3ip_ok
                and not bad)

    for attempt in range(1, 5):
        try:
            conn = ConnectHandler(device_type="arista_eos_telnet", host="127.0.0.1",
                                  port=port, global_delay_factor=2, timeout=30)
            try:
                ok = push_and_verify(conn)
                return 0 if ok else 1
            finally:
                try: conn.disconnect()
                except Exception: pass
        except Exception as e:
            print(f"attempt {attempt}: session error {e!r} -> retry 20s")
            time.sleep(20)
    print("all attempts failed")
    return 1


if __name__ == "__main__":
    sys.exit(main())

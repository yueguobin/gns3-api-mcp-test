# cEOS-1 24 口测试——VPCS ping 结果（12-10）

拓扑：resee 项目 fd44b16a，cEOS-1 adapters=25（Ma1+Et1..Et24），PC1..PC24 各挂 Et1..24。
配置通道：cEOS=netmiko arista_eos_telnet（ceos_24if_config.py，含 no-switchport 修复）；
VPCS 配置/ping=MCP vpcs_config_set；建节点/连线/启停=MCP node_create/link_create/node_start。

## L2 组（Et1..12 access vlan 101..112 + SVI Vlan101..112 = 10.x.0.1/24）

| PC | 接口 | VLAN | ping 目标(SVI) | 结果 | 延迟 |
|----|------|------|----------------|------|------|
| PC1 | Et1 | 101 | 10.101.0.1 | PASS 5/5 | 0.8–2.4ms |
| PC2 | Et2 | 102 | 10.102.0.1 | PASS 5/5 | 0.8–2.3ms |
| PC3 | Et3 | 103 | 10.103.0.1 | PASS 5/5 | 0.9–1.7ms |
| PC4 | Et4 | 104 | 10.104.0.1 | PASS 5/5 | 0.6–1.7ms |
| PC5 | Et5 | 105 | 10.105.0.1 | PASS 5/5 | 0.9–2.8ms |
| PC6 | Et6 | 106 | 10.106.0.1 | PASS 5/5 | 1.0–1.9ms |
| PC7 | Et7 | 107 | 10.107.0.1 | PASS 5/5 | 1.0–2.4ms |
| PC8 | Et8 | 108 | 10.108.0.1 | PASS 5/5 | 0.7–1.4ms |
| PC9 | Et9 | 109 | 10.109.0.1 | PASS 5/5 | 0.6–2.3ms |
| PC10 | Et10 | 110 | 10.110.0.1 | PASS 5/5 | 1.0–2.5ms |
| PC11 | Et11 | 111 | 10.111.0.1 | PASS 5/5 | 0.4–0.7ms |
| PC12 | Et12 | 112 | 10.112.0.1 | PASS 5/5 | 0.5–0.8ms |

路径：VPCS → Et1(access) → VLAN 101 → SVI → CPU，验证每口 L2 数据面 + 独立 VLAN 隔离。

## L3 组（Et13..24 no-switchport 路由口 = 10.j.0.1/24）

| PC | 接口 | ping 目标(路由口) | 结果 | 延迟 |
|----|------|-------------------|------|------|
| PC13 | Et13 | 10.13.0.1 | PASS 5/5 | 0.06–0.11ms |
| PC14 | Et14 | 10.14.0.1 | PASS 5/5 | 0.06–0.12ms |
| PC15 | Et15 | 10.15.0.1 | PASS 5/5 | 0.07–0.13ms |
| PC16 | Et16 | 10.16.0.1 | PASS 5/5 | 0.08–0.15ms |
| PC17 | Et17 | 10.17.0.1 | PASS 5/5 | 0.04–0.12ms |
| PC18 | Et18 | 10.18.0.1 | PASS 5/5 | 0.05–0.12ms |
| PC19 | Et19 | 10.19.0.1 | PASS 5/5 | 0.04–0.08ms |
| PC20 | Et20 | 10.20.0.1 | PASS 5/5 | 0.03–0.09ms |
| PC21 | Et21 | 10.21.0.1 | PASS 5/5 | 0.04–0.07ms |
| PC22 | Et22 | 10.22.0.1 | PASS 5/5 | 0.05–0.14ms |
| PC23 | Et23 | 10.23.0.1 | PASS 5/5 | 0.05–0.14ms |
| PC24 | Et24 | 10.24.0.1 | PASS 5/5 | 0.04–0.13ms |

路径：VPCS → Etj(routed) 直连 ARP/ICMP，验证每口 L3 转发（亚毫秒=内核快速路径）。

## 判定

**24/24 业务口全部可用，L2 12/12 + L3 12/12 ALL-GREEN。**

## 过程定案（新坑入库）

1. adapters 顶层 PUT 被静默丢弃——字段在 properties 子树（`{"properties": {"adapters": 25}}`），P07 契约。
2. 24→25 的原因：adapter 0 = Ma1 管理口，24 适配器只有 23 个业务口；用户改的 24 到不了 24 个 VPCS。
3. cEOSLab 4.37 物理口默认 switchport：直接 ip address 落配置但被忽略，警告
   `! IP configuration will be ignored while interface EthernetX is not a routed port.`
   （`!` 前缀躲过 `%` 错误过滤）；L3 口必须先 `no switchport`。
4. 25 口首启 boot 期 Cli 会重启（show version 通后 ~5s exec 会话 sock 即 None），
   配置推送须 ready 后静置 30s 再新连接+重试。

# vJunos-router / vJunos-switch L2+L3 能力轮报告（12-13）

- 项目：`vjunos-l2l3-test`（ad9d2bce-fd96-41f8-8f07-96b7b6adc867）
- 被测：vJunos-router 26.2R1.7（qemu，5G RAM）×1、vJunos-switch 26.2R1.7（qemu，8G RAM，需 KVM vmx）×2、VPCS ×4
- 通道：console_type=telnet；netmiko device type 对齐 cJunosEvolved = `gns3_junos_telnet`（12-13 落到两个 vJunos 模板上）
- 服务器：3.1.0.dev9+8f4f249c5

## 拓扑

```
            R1 (vJunos-router)
           /|            |\
   ge-0/0/0 |            | ge-0/0/1
            |             |
  10.0.12.0/30       10.0.13.0/30
            |             |
   SW1 (vJunos-switch) == trunk == SW2 (vJunos-switch)
    ge-0/0/1 ──────────── VLAN 10/20 ──────────── ge-0/0/1
      |      |                        |      |
    ge-0/0/2 ge-0/0/3              ge-0/0/2 ge-0/0/3
      |      |                        |      |
     PC1    PC2                      PC3    PC4
   V10    V20                      V10    V20
```

## 编址

| 网段/节点 | 值 |
|---|---|
| R1 ge-0/0/0 ↔ SW1 ge-0/0/0 | 10.0.12.1/30 ↔ 10.0.12.2/30（routed port，交换机侧能力探针） |
| R1 ge-0/0/1 ↔ SW2 ge-0/0/0 | 10.0.13.1/30 ↔ 10.0.13.2/30 |
| SW1/SW2 ge-0/0/1 | trunk（VLAN 10 + 20） |
| SW1 ge-0/0/2、SW2 ge-0/0/2 | access VLAN 10 |
| SW1 ge-0/0/3、SW2 ge-0/0/3 | access VLAN 20 |
| VLAN 10 | 192.168.10.0/24：irb.10 SW1=192.168.10.1、SW2=192.168.10.2 |
| VLAN 20 | 192.168.20.0/24：irb.20 SW1=192.168.20.1、SW2=192.168.20.2 |
| lo0 | R1=1.1.1.1/32、SW1=1.1.1.2/32、SW2=1.1.1.3/32 |
| PC1 | 192.168.10.10/24 gw 192.168.10.1 |
| PC2 | 192.168.20.10/24 gw 192.168.20.1 |
| PC3 | 192.168.10.11/24 gw 192.168.10.2 |
| PC4 | 192.168.20.11/24 gw 192.168.20.2 |
| OSPF | area 0：R1 ge-0/0/0+ge-0/0/1+lo0(passive)；SW×2 各自 routed 口 + irb.10 + irb.20 + lo0(passive) |

## 测试项

### 通道
| 编号 | 标题 | 结果 |
|---|---|---|
| 测试C1 | device_show_run 走 gns3_junos_telnet（MCP show 通路） | **PASS**（R1 Model vmx / Junos 26.2R1.7） |
| 测试C1b | device_config_send 走 gns3_junos_telnet（MCP config 通路） | **FAIL**：`netmiko_commit (failed)`（Subtask 级报错，真因在 server 侧） |
| 测试C1c | stock `juniper_junos_telnet` 经 MCP device 工具 | **FAIL**：server 双闸白名单直接拒绝（"not supported for GNS3 console automation ... SSH-only Netmiko device types cannot connect"，8 类型名单无 Juniper 系 telnet 型） |
| 测试C1d | stock `juniper_junos_telnet` **直连** console 端口（`docker33/vjunos_netmiko_stock_test.py`） | **PASS 15/15**：连接 1.9s / show / send_config_set（118 字符 hash 长行零分裂）/ commit 1.9-3.8s 出 `commit complete` / 重连共享会话（prompt 变 root@R1>）。**反推 C1b 失败是 server runner 侧实现问题，与 Junos 设备无关** |
| 测试C2 | node_console_exec 直连 console 推配置 | **不可靠**：0.3s 行节拍 vs vJunos 串口慢 CLI（单命令 2-10s）→ 行分裂/输入跑在 prompt 前（详见发现 3/4/5）；读侧（regrep/单行）可用 |

**通道结论**：vJunos-router/switch 的自动化配置推送，当前 server 只读通路（device_show_run @ gns3_junos_telnet）可用；写通路 = stock `juniper_junos_telnet` 直连 console 端口（本仓库 `docker33/vjunos_netmiko_stock_test.py` 模式）。

### L2（vJunos-switch）
| 编号 | 标题 | 结果 |
|---|---|---|
| 测试L2-1 | VLAN 创建 + access 端口成员 | **PASS**（`vlan members <n>` 混血语法，commit + show vlans 三口成员确认） |
| 测试L2-2 | trunk 端口 + 跨交换机同 VLAN 连通 | **PASS**（PC1↔PC3、PC2↔PC4、PC4↔PC2 全 5/5 回包 ~1.1-1.4ms） |
| 测试L2-3 | VLAN 隔离（L3 未起时） | **PASS**（PC1→PC2 / PC2→PC3 / PC3→PC4 全部 `host not reachable`，网关缺位即隔离） |
| 测试L2-4 | MAC 学习表 | **PASS**（两台各 4 条，V10/V20↔ge-0/0/x 映射全对，default-switch 实例） |
| 测试L2-5 | STP | **不可用**（见发现9：`stp` 不存在直接 syntax error；`rstp`/`vstp` 静默吞掉零反馈；show bridge 恒 "not enabled"） |
| 测试L2-6 | irb SVI 状态 + ARP 表 | **PASS**（irb.10/20 up/up 带地址；ARP 表 irb↔trunk 侧 MAC 映射正确） |
| 测试L2-7 | R1 上 L2 family 能力边界探针 | **PASS（边界确认）**：`family ethernet-switching`/`family bridge` 进候选但带 `## Warning: statement ignored: unsupported platform (vmx)`，commit 静默跳过——R1 定性 L3-only 设备 |

### L3
| 编号 | 标题 | 结果 |
|---|---|---|
| 测试L3-1 | vJunos-switch 物理口 routed port（family inet）能力探针 | **PASS**（ge-0/0/0 直配 family inet address，commit 通过，10.0.12.0/30、10.0.13.0/30 全 up） |
| 测试L3-2 | OSPF 邻接 | **PASS**（5 邻接全 Full：R1↔SW1、R1↔SW2、SW1↔SW2 过 irb.10 + irb.20 双邻接；R1 侧见 2、SW 侧各见 3） |
| 测试L3-3 | 路由传播 + lo0 跨设备互通 | **PASS**（lo0 全互达 3/3 回包 ~1.2-1.6ms；OSPF 路由表互见 loopback+对端网段；R1 对 192.168.10/20.0/24 ECMP 双下一跳） |
| 测试L3-4 | 跨 VLAN 跨交换机端到端 | **PASS**（PC1→PC4、PC3→PC2、PC2→PC1 全通 ttl=63；trace 路径 PC1→SW1 irb.10→直穿 trunk→PC4——SW1 到 SW2 的 VLAN 网段走 OSPF 直连 irb 路径 metric 1，胜过经 R1 的 metric 2） |

## 发现/问题清单

### 发现1：vJunos 工厂配置 commit 强制要求 root-authentication（阻断级）
- 三台全新 vJunos（router/switch 同款）`set system host-name X` 后 `commit` 一律报：
  `Missing mandatory statement: 'root-authentication'` → `error: commit failed: (missing mandatory statements)`
- 模板 usage 宣称 "Default user is root. No password is needed"，但 Junos commit 校验不管这个——
  **任何首次 commit 都必须带 root-authentication（或一个带认证的 login user）**
- 本轮修法：`set system root-authentication encrypted-password "$6$gns3root$..."`（cJunosEvolved 平台同款哈希，明文 admin@123）。副作用：**重启后 console root 登录需要密码**（当前热会话不受影响）
- 建议 vJunos 模板 usage 补一条："首次 commit 需先设 root-authentication"

### 发现2：console 分页器滞留吞掉后续全部输入（阻断级，已踩实）
- `show interfaces terse` 若未先 `set cli screen-length 0`，串口 CLI 进入 `---(more)---` 分页；
  **console 会话断开后分页器不退出**，滞留在分页器里
- 之后任何输入被分页器解释：SW2 实测整段 config 推送被吃掉——行被当成分页器保存文件名
  （`Filename: et system host-name SW2 / could not open file ...`），搜索键触发 `Match for: mit and-quit`，
  **零配置落盘**
- 修法：任何 show 前先 `set cli screen-length 0`（gns3_junos_telnet 驱动的 session_preparation 自带；
  node_console_exec 路径需手工做）；滞留恢复 = 真实 Ctrl-C（`\u0003`）+ q 退出分页器

### 发现3：node_console_exec 0.3s 行节拍 vs vJunos 慢 CLI → 行分裂（写通路不可靠）
- vJunos 串口 CLI 单命令处理 2-10s（VM 串口慢），console 工具固定 ~0.3s 行间投递 →
  下一行落在 CLI 尚未处理完上一行时
- 实测三种症状：①长行在尾部被打断（`vlan-members` 与尾参 `10` 分离，libtecla `\b` 重绘残迹）；
  ②短行编辑路径整批 syntax error（4 行 × 2 碎片 = 8 个 error，含 19 字符的 `set vlan-members 10`）；
  ③交互 prompt（plain-text-password）的输入跑在 `New password:` 出现之前，后续行被当密码吃掉
  （R1 的 `commit and-quit` 被当密码输入）
- 对照：单命令单调用（调用间隔天然拉开）可靠；netmiko 直连 `send_command_timing` 逐行最可靠

### 发现4：netmiko send_config_set 默认回显校验（cmd_verify）同样死于 vJunos 串口
- stock JuniperTelnet `send_config_set` 默认等**命令回显**作为行终止符——vJunos libtecla 重绘
  把回显搞乱，`Pattern not detected: 'set\ vlan\-members\ 10'` ReadTimeout
- 顶层短命令（`set system host-name R1`、118 字符 hash 行）恰好能匹配；edit 相对路径行全灭
- **修法：`send_command_timing` 逐行（等提示符不校验回显）**，或 netmiko `cmd_verify=False`

### 发现5：失败会话把串口留在 config mode + 半套未提交候选（连锁坑）
- device_config_send 失败（netmiko_commit）/脚本异常退出时，串口 CLI 停在 `[edit] root#`，
  候选配置里留着半套改动；下一次连接（无论 netmiko 还是 console 工具）都在这个脏状态上继续
- 防御：连接后先 `find_prompt`，prompt 以 `#` 结尾则 `rollback 0` + `exit` 清场
  （脚本内 `ensure_operational()` 已固化该模式）

### 发现6：vJunos-switch 是 ELS/非 ELS 混血语法（配置坑）
- trunk 关键字用 **ELS** 的 `interface-mode trunk`（接受，commit 校验器报错文案直接说
  "For trunk interface, please ensure either vlan members i..."）
- 但 VLAN 成员 `vlan-members 10`（ELS 标准语法）**不存在**：`set vlan-members ?` →
  `No valid completions`，顶层/单行干净投递仍 syntax error——之前一度误归因于串口行分裂，
  语法探针（`docker33/vjunos_vlan_syntax_probe.py`）定案
- 实际成员语法是**非 ELS 老语法** `vlan members 10`（`vlan` 层级 + `members`），无 syntax error
- 有效组合：`interface-mode trunk` + `vlan members 10`（混血），bracket 列表 `vlan members [ 10 20 ]`、
  范围 `10-20`、`all` 均未在探针中通过（本轮只验证逐行 `vlan members <n>` 形式）

### 发现8：vJunos-switch 默认无 STP 且 STP 家族实际不可用（静默失败，两种机制）
- `show spanning-tree bridge` → `Spanning-tree is not enabled at global level`（MX 血统空配置）
- 开启尝试三种形态：`set protocols stp` → **syntax error**（不存在）；`set protocols rstp` / `set protocols vstp`
  → **静默吞掉**（CLI 零报错、语句不进候选配置、`show | compare` 零 diff、`display set` 无踪影）
- 对照 R1 侧机制不同：`set interfaces ... family ethernet-switching` **进候选配置**，但带
  `## Warning: statement ignored: unsupported platform (vmx)` 注释，commit 静默跳过
- **通用陷阱：vJunos 平台上 "set 无报错 + commit PASS" 不代表能力存在**——schema token 可在平台
  未实现时静默丢弃（SW）或标注忽略（R1）。能力探针必须 `show | compare` / `display set` 复核落盘，
  且 `show configuration` 全文扫 "statement ignored" 注释

### 发现7：MCP device_config_send 失败真因定位线索（server 侧）
- gns3_junos_telnet show 通路正常、config 通路 `netmiko_commit (failed)`（Subtask 级，无细节出 band）
- stock 驱动直连同一台设备 commit 1.9-3.8s 正常 → 设备侧无问题，问题在 server runner/驱动组合
  （候选：server 侧驱动未同步测试仓库 889fd1c 的轮询修复 / runner 配置模式会话管理差异）
- 真因需服务端日志佐证（本部署 stdout 不落盘，后续可单独排）


## 证据

| 产物 | 路径 |
|---|---|
| 通道定案脚本（stock 直连 15/15） | `docker33/vjunos_netmiko_stock_test.py` |
| L2 配置推送脚本 | `docker33/vjunos_l2_config.py` |
| L3 配置推送 + OSPF 验证脚本 | `docker33/vjunos_l3_config.py` |
| VLAN 语法探针 | `docker33/vjunos_vlan_syntax_probe.py` |
| RSTP 探针 | `docker33/vjunos_rstp_probe.py` |
| out 产物 | `docker33/out/run-20261213-223645-vjunos-stock-netmiko/`（15/15 session logs）、`run-20261213-224451-vjunos-l2cfg/`（6/6）、`run-20261213-224722-vjunos-l3cfg/`（9/12，3 FAIL 系断言写法）、`*-vjunos-vlan-probe/`、`*-vjunos-rstp-probe/` |
| 拓扑资产 | GNS3 项目 `vjunos-l2l3-test`（ad9d2bce，7 节点 7 链路），vJunos 模板 netmiko_device_type=gns3_junos_telnet（12-13 落地） |

## 结论

**vJunos-router 26.2R1.7 / vJunos-switch 26.2R1.7 在 GNS3 上的 L2/L3 能力矩阵（本轮实测）**

| 能力 | vJunos-router | vJunos-switch |
|---|---|---|
| VLAN + access/trunk | —（L2 family 被 unsupported platform 忽略） | ✅（混血语法 `interface-mode trunk` + `vlan members <n>`） |
| MAC 学习 | — | ✅（default-switch 实例，跨 trunk 正确） |
| STP | — | ❌（stp 不存在；rstp/vstp 静默吞） |
| irb SVI | — | ✅（多 SVI + 同 VLAN 双交换机双网关可行） |
| 物理口 L3（family inet） | ✅ | ✅ |
| OSPF（含 irb 上多邻接、ECMP） | ✅ | ✅ |
| 跨 VLAN 跨交换机端到端 | ✅（经路由） | ✅（irb 网关 + OSPF 直连路径） |

**vJunos 是可用的 L2/L3 双栈仿真平台**，与 cJunosEvolved（L3-only、数据面 2kpps 模拟）互补：
数据面为 QEMU+virtio 真内核路径（ping ~1.2ms，无 cJunos 的模拟瓶颈），boot ~3 分钟即到 login
（远快于模板标注的 10-15 分钟）。运营面核心坑 = 发现1（root-auth 强制）、发现6（混血语法）、
发现2/3/4/5（console 自动化三重陷阱）、发现8（静默失败陷阱）。

**通道建议**：server 侧需 ①把 889fd1c 驱动修复搬到 gns3-server（修 device_config_send）②评估把
`juniper_junos_telnet`（stock JuniperTelnet）加入 device_types 白名单——直连实测 15/15 说明 stock
驱动对 vJunos qemu telnet 串口完全适配；模板 netmiko_device_type 维持 gns3_junos_telnet（白名单现状下的唯一可用值）。

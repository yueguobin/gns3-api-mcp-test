# vJunos MCP 复测轮报告（12-13 晚）

- 触发：gns3-server 升级到 `3.1.0.dev9+868a20248`，`/v3/netmiko/device_types` 白名单 8→9 类型，新增 **`juniper_junos_telnet`**（stock JuniperJunosTelnet，上轮 C1c 被拒的缺口补上）
- 项目：`vjunos-l2l3-test`（ad9d2bce），模板/节点 netmiko_device_type 全切 `juniper_junos_telnet`
- 凭据模型（用户口径）：**登录凭据只读节点 `default_username`/`default_password` 字段**，调用参数里带 username/password 无效

## 测试矩阵

| 编号 | 项目 | 结果 |
|---|---|---|
| 测试M1 | 模板/节点 device type 切 `juniper_junos_telnet`（template_update ×2 + node_update ×3） | **PASS**（node_update 白名单接受；9 类型确认经 API `/v3/netmiko/device_types`） |
| 测试M2 | `device_show_run` 出厂态（root 无密码，default_username=root / default_password=null） | **PASS 3/3**（重建后 R1/SW1/SW2 show version 全文回读，prompt `root>`）；新 R1 复测 PASS（`Model: vmx / Junos: 26.2R1.7`） |
| 测试M3 | `device_config_send`（`set system host-name R1` + root-auth encrypted-password 行，同批规避交互式） | **部分**：配置落盘 ✅；commit **设备侧实际成功** ✅（`show system commit` 见 commit 0 `2026-12-13 15:32:36 UTC by root via cli`，prompt 变 `root@R1>`）；但 runner 报 `netmiko_commit (failed)` ❌ —— **假阴性** |
| 测试M4 | 带密码登录（设备已 commit root-auth + 节点 default_password=admin@123） | **FAIL**：console 干净 `login:` 态 + 节点字段凭据仍 `netmiko_multiline (failed)`；**本机 stock netmiko 同凭据同节点 4.2s PASS**（session-stock-R1-password-login-PASS.log）→ runner 侧缺陷 |
| 测试M5 | 对照 PC1（gns3_vpcs_telnet，无登录流程） | **PASS**（runner/console 通路本身正常，失败随登录环节走） |

## 发现

### 发现R1：vJunos 不扛硬关机（本轮最大坑，阻断级）
- 关项目时 `on_close=power_off` 硬杀 qemu；重启后三台 `cli` 全坏：
  `ld-elf32.so.1: Shared object "libddl-access.so.1" not found, required by "cli"`
- console 落 FreeBSD shell，`cli` 二进制起不来 → netmiko juniper 驱动 session_preparation 的 `set cli screen-width 511` 被 shell `set:` 内建吃掉 → ReadTimeout → MCP 两 device type 全灭
- **删除节点重建（新 linked-clone 盘）即愈** —— 损坏在盘态，非配置。vJunos 停机必须走优雅 `request system halt`，硬关机必坏

### 发现R2：netmiko_commit 假阴性（server runner 侧，上轮 C1b 同因，新构建仍在）
- commit 实际成功（commit 历史 + prompt 变更双证据），runner 仍报 failed
- 候选真因：commit 输出识别 pattern 或轮询窗；待 server 日志定位

### 发现R3：runner 带密码 telnet 登录失败
- 设备要密码 + 节点字段有密码 → MCP 登录挂；本机 stock 同凭据过
- 无法从外部区分"密码处理缺陷"vs"节点字段缓存"，需 server 日志

### 发现R4：vJunos 行为学补充
- op 模式 `show configuration` 显示 **committed** 配置（candidate 改动后仍显示旧值，与假设相反）
- `run` 前缀不支持（`unknown command`）
- 设备 commit 过 root-auth 后，rollback 到出厂 + commit 被设备拒（`Missing mandatory statement: 'root-authentication'`）—— **回不去无密码出厂态，只能删节点重建**

## 证据

| 产物 | 路径 |
|---|---|
| 旧 R1 cli 损坏现场（libddl-access 丢失） | out/run-20261213-235354-vjunos-mcp-retest/session-stock-R1-cli-broken.log |
| SW1/SW2 停机后 boot 阶段卡死现场 | 同目录 session-stock-SW{1,2}-boot-phase.log |
| 本机 stock 同凭据 PASS 对照（4.2s） | 同目录 session-stock-R1-password-login-PASS.log |
| rollback/committed-config/commit 被拒链 | 同目录 session-rollback*.log、session-committed-config-show-R1.log、session-delete-rootauth-commit-rejected-R1.log |

## 当前项目状态

- `vJunos-router-1`（新 R1，console 5005）/ SW1（5006）/ SW2（5003）全部**出厂态**（root 无密码、juniper_junos_telnet、default_username=root）；4 PC + 7 链路完整；L2/L3 配置未推
- 运营口径：MCP 读通路在出厂态全绿；恢复拓扑配置时首推须带 root-auth 行（commit 报错忽略、以 `show system commit` 复核为准），随后节点 default_password 同步回填

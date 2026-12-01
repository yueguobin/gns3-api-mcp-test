# GNS3 Netmiko Device Type 白名单分支冒烟测试报告（阶段 43）

| 项 | 内容 |
|---|---|
| 测试日期 | 2026-12-01 23:36 起（单轮，~25 min） |
| 被测对象 | 本地分支 **`netmiko-device-type-allowlist`**（基于 3.1，5 提交已推 origin），活体 server `127.0.0.1:3080` **3.1.0.dev8+a80230764** 即该树；方案对应上游跟踪 issue **GNS3/gns3-server#3135**（基线 3.1） |
| 测试范围 | **三道闸全链冒烟**：闸1 曝光（`GET /v3/netmiko/device_types` 白名单）、闸2 模板写入口（create/update 拒列表外值+清除语义）、闸3 执行（runner 入口 per-device 校验）；另含 console_type 守卫、内置 VPCS 模板字段化、节点继承、普通模板 CRUD 回归，共 11 项 |
| 测试方式 | **黑盒 API 冒烟**：curl 走 controller REST API（Bearer token，admin 认证）+ MCP device 工具（`device_show_run`，执行闸真验证路径）。只记录功能行为，不做代码层分析 |
| 结果标记 | **测试 1–11 全部通过，零分支缺陷**。6 条意外发现均非缺陷（响应形状/MCP 描述滞后/存量模板双写残留等），见 §3 |

## 0. 测试环境

### 0.1 部署核验（测试当日实测）

- **controller**：`http://127.0.0.1:3080`，`GET /v3/version` → `{"controller_host":"127.0.0.1","version":"3.1.0.dev8+a80230764","local":false}`——与分支树 a80230764 一致。
- **端点确认**：`/openapi.json`（在根路径，非 `/v3` 下）中 netmiko 相关路径**有且仅有** `/v3/netmiko/device_types`。
- **认证**：`POST /v3/access/users/authenticate` `{"username":"admin","password":"admin"}` → `access_token`（`expires_in` 86400），后续全部请求带 `Authorization: Bearer <token>`。

### 0.2 冒烟素材（全部测后清理，环境零残留）

| 素材 | 标识 | 终态 |
|---|---|---|
| 冒烟项目 | `netmiko-allowlist-smoke`（`901f5844`） | 测试结束 close + delete |
| 冒烟节点 | PC1（`0c8d1108`，builtin VPCS 模板 `52136454` 实例化，默认名 `PC{0}` 生效） | 随项目删除 |
| 模板闸素材 | `mcp-smoke-rej`（400 未落库）/ `mcp-smoke-ok`（`ce7e16f3`）/ `mcp-smoke-plain` | 均已删，`/v3/templates` 零残留 |
| MCP 通道 | my_gns3_server：node_create / node_start / node_stop / device_show_run / project_close / project_delete | — |

**现有项目全程未触碰**：所有写操作只落在上表自建素材上。

## 1. 测试项结果总表

| 测试项 | 内容（括号内为交接清单原 ID） | 结果 |
|---|---|---|
| 测试1 | 曝光闸：GET /v3/netmiko/device_types → 200；恰好 5 项、按名排序、每项 note 非空、netmiko_version=4.8.0（A1） | ✓ |
| 测试2 | 排除面：fortinet / autodetect / `*_ssh` / `generic_*` / nokia_sros_telnet / 裸 cisco_ios 全不在（A2） | ✓ |
| 测试3 | 模板闸拒非法值：POST templates `netmiko_device_type:"fortinet"` → 400，message 含 fortinet + 完整支持清单；未落库（B1） | ✓ |
| 测试4 | 合法建 + 非法改：201（cisco_ios_telnet）→ PUT `generic_telnet` → 400（B2） | ✓ |
| 测试5 | 清除语义：PUT `{"netmiko_device_type":""}` → 200，值 `""`（B3） | ✓ |
| 测试6 | 模板删除：DELETE → 204（B4） | ✓ |
| 测试7 | 内置 VPCS 模板：字段 `gns3_vpcs_telnet`，无 `device_type:` tag 残留（C） | ✓ |
| 测试8 | 节点继承：冒烟项目建 VPCS 节点，节点 JSON 字段 = `gns3_vpcs_telnet`（D1） | ✓ |
| 测试9 | 节点级覆盖无闸 + 执行闸：PUT 节点 `fortinet` → 200（无节点级闸，设计如此）；启动后 MCP device_show_run → **per-device failed + 完整支持清单**（D2） | ✓ |
| 测试10 | console_type 守卫：字段还原合法值 + `console_type:"none"` → per-device failed，明说要求 telnet（E） | ✓ |
| 测试11 | 回归：无字段普通模板 CRUD（201/200/204）、GET /v3/templates 正常、测后零残留（F） | ✓ |

## 2. 关键过程记录

### 2.1 闸1 曝光（测试 1/2）

- 响应形状：**对象包裹** `{"netmiko_version":"4.8.0","device_types":[...]}`；条目键名为 `name`（非 device_type），另有 `telnet:true` / `custom` / `note`。
- 5 项：`cisco_ios_telnet`、`cisco_xr_telnet`、`gns3_huawei_telnet_ce`、`gns3_ruijie_telnet`、`gns3_vpcs_telnet`；前两个 `custom:false`（GNS3 自定义 driver 的三个 `custom:true`）；note 均为带实测结论的验证说明（如 XRd 的 "Use a wide console geometry (e.g. 511x10000) to avoid pager prompts"）。

### 2.2 闸2 模板写入口（测试 3–6）

400 message 实录（B1/B2 同文案）：

```text
Netmiko device type 'fortinet' is not supported for GNS3 console automation. The device
command runners connect to the node console endpoint, which is a Telnet serial console;
SSH-only Netmiko device types cannot connect to it. Supported device types: cisco_ios_telnet,
cisco_xr_telnet, gns3_huawei_telnet_ce, gns3_ruijie_telnet, gns3_vpcs_telnet.
See GET /v3/netmiko/device_types for the full list with notes.
```

- `mcp-smoke-rej` 400 后 `GET /v3/templates` 复查 0 命中——**拒了就不落库**。
- 清除语义（B3）200 返回值 `""`；无字段普通模板增删改照常（测试 11）。

### 2.3 闸3 执行 + console 守卫（测试 9/10）

- D2：PUT 节点 `{"netmiko_device_type":"fortinet"}` → **200**（无节点级闸，交接边界声明一致）；node_start 后 MCP `device_show_run`：

```text
{"device_name": "PC1", "status": "failed", "error": "Device 'PC1': Netmiko device type
'fortinet' is not supported for GNS3 console automation. ... Supported device types: ...
See GET /v3/netmiko/device_types for the full list with notes."}
```

per-device in-band failed + 完整支持清单，**不再是裸 `netmiko_multiline (failed)`**——闸3 的核心交付实锤。

- E：节点字段还原 `gns3_vpcs_telnet`、`console_type:"none"`（须先 node_stop，运行中 PUT 409）→ device_show_run：

```text
Device 'PC1': the Netmiko device tools require console_type 'telnet' (this node uses 'none').
The GNS3 'ssh' console type is not a real SSH endpoint, and console types without a CLI
(vnc, spice, http) cannot be automated.
```

守卫是**配置层检查**，节点 stopped 状态同样触发。

## 3. 观察与偏差记录（均非分支缺陷）

1. **响应形状与交接清单措辞不同**：`device_types` 对象包裹、条目键 `name`——非缺陷，记录备查。
2. **fork 裸 API 建节点要求显式字段**：`POST /v3/projects/{id}/nodes` template_id-only → 422（强制 name/node_type/compute_id）；节点操作走 MCP node_create（后端已封装字段）。
3. **MCP `device_show_run` 工具描述滞后**：仍写「须 device_type: tag，无 tag 报 tag not found」，与分支「tag 不再被读、只认 `netmiko_device_type` 字段」不一致；**实测行为已按字段走**（测试 9/10 为证）。唯一可行动反馈点，归 MCP 后端维护侧。
4. **存量 5 个 Cisco 模板「字段+tag 双写」残留**：IOU L2 / IOU L3 / IOSv / 7200 / 3725 的 `netmiko_device_type=cisco_ios_telnet` 已设、`device_type:` tag 未清——功能以字段为准不受影响（migration shim 只管 appliance 安装路径，设计如此），纯观感残留。
5. **console_type=none 同拒**：交接清单列的是 ssh/vnc/spice/http，实测 none 也拒——与「仅认 telnet」一致且错误文案正确点明实际值，属更严方向的口径吻合。
6. **运行中节点改 console_type 409**：GNS3 既有规则（stop→改→start），非本分支引入。

## 4. API 契约要点与坑清单（实测）

| 要点 | 说明 |
|---|---|
| device_types 响应 | 对象包裹 `{"netmiko_version","device_types":[...]}`；条目键 `name`/`telnet`/`custom`/`note` |
| openapi 位置 | `/openapi.json`（根路径，非 `/v3` 下）；netmiko 路由仅 `/v3/netmiko/device_types` 一条 |
| 模板闸 | create/update 双路拦列表外值；`""`/未设放行；400 message 自带完整支持清单 |
| 节点闸边界 | node PUT 不设模板闸（设计如此），运行时由执行闸兜底 |
| 执行闸错误 | per-device in-band `failed` + 支持清单，不再裸 netmiko_multiline |
| console 守卫 | 仅认 `telnet`；none/ssh/vnc/spice/http 均拒；stopped 节点同样触发 |
| console_type 修改 | running → 409；须 stop → PUT → start |
| 裸 API 建节点 | 强制 name/node_type/compute_id，template_id-only 422；走 MCP node_create |
| 认证 | `/v3/access/users/authenticate` → Bearer token（86400s） |

## 5. 结论与遗留

- **分支 `netmiko-device-type-allowlist` 三道闸 + console 守卫冒烟 11/11 全过，零分支缺陷**：曝光白名单、模板写入口拦截+清除语义、执行闸 per-device 错误、内置 VPCS 字段化、节点继承、普通 CRUD 回归均符合设计口径。
- 唯一可行动反馈点：**MCP device 工具描述仍写 tag 语义**（§3.3），滞后于分支字段语义，建议 MCP 后端同步。
- 环境**已全清**（区别于阶段 41 的保留）：项目/节点/模板零残留，现有项目未触碰。
- 未覆盖（冒烟范围外）：WebUI 下拉框实际渲染与 notInList 手输路径、SSH 型准入轴（host/port 覆写机制）、appliance install（.gns3a）经模板闸的真实案例、custom_netmiko 注册端点、并发写入口。

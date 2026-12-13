# netmiko_device_type 标记复测轮（12-14）

- **口径**：行为测试（不读 server 代码），MCP `device_show_run` 冒烟为主。全部结果为 MCP 工具返回的实测输出（来源标注：MCP 实测）。
- **环境**：localhost:3080，server 为 fields 白名单修复版；netmiko 4.8.0（`GET /v3/netmiko/device_types` 实测返回）。
- **项目**：`netmiko-retest-1214 = 92162aa2-8fc2-4a3e-a496-d7fbf3f08e77`，12 节点（每模板 1 台），`node_start_all` 后约 5s 全部进程级 started（API 语义=进程拉起，非 CLI 就绪）。

## 测试项

### 测试1 template_list fields 放开 `netmiko_device_type` — PASS
上轮（12-13）该字段被白名单拒（`Unknown fields: ['netmiko_device_type']`），本轮 MCP `template_list` 直接返回。59 模板中 **12 个已标记**，逐值与 12-13 裸 API 盘点一致：

| 模板 | template_type | netmiko_device_type |
|---|---|---|
| Cisco 3725 / Cisco 7200 | dynamips | cisco_ios_telnet |
| Cisco IOU L2 / Cisco IOU L3 | iou | cisco_ios_telnet |
| Cisco IOL-L2 / Cisco IOL-XE | docker | cisco_ios_telnet |
| Cisco IOSv | qemu | cisco_ios_telnet |
| XRd Control Plane | docker | cisco_xr_telnet |
| cEOS | docker | gns3_arista_ceos_telnet |
| SRLinux | docker | gns3_nokia_srl_telnet |
| cJunosEvolved | docker | gns3_junos_telnet |
| VPCS | vpcs | gns3_vpcs_telnet |

行为细节：docker/qemu/iou/dynamips/vpcs 类未标记时返回 `"netmiko_device_type": null`；Cloud/NAT/ethernet_switch/hub/frame_relay/atm 等内置类型**整个键不出现**。工具 description 的 available_fields 仍列旧 13 个字段（文档滞后）。

### 测试2 fields 放开 `appliance_metadata` — PASS
同一次调用顺带探针，全量返回厂商/凭据元数据（XRd admin/cisco、cJunosEvolved admin/admin@123、VyOS vyos/vyos；NFS-ImageServer 为 null，内置类型无此键）。

### 测试3 节点级继承与可见性 — PASS (12/12)
`node_create` 批量建 12 节点，响应里每台都带 `netmiko_device_type`（=模板值），node 级 fields 白名单也含此字段。console_type：dynamips/iou/qemu/docker-IOL/VPCS = telnet；XRd/cEOS/SRL/cJunos = docker_exec。

### 测试4 device_show_run 冒烟矩阵 — PASS (12/12)
每台两条只读命令，全部 status=success 且输出完整回读：

| 节点 | 类型 | 命令 | 设备侧证据（实测输出摘录） |
|---|---|---|---|
| VPCS1 | gns3_vpcs_telnet | show | `NAME IP/MASK … VPCS1 0.0.0.0/0`，prompt `VPCS1>` |
| C7200 | cisco_ios_telnet | show version / show ip int brief | `7200 Software … 15.2(4)M11`，7206VXR NPE400 |
| C3725 | cisco_ios_telnet | 同上 | `12.4(15)T14`，2 FE |
| IOU-L2 | cisco_ios_telnet | 同上 | IOSXE `17.18.2` L2 镜像，16E 全 up |
| IOU-L3 | cisco_ios_telnet | 同上 | IOSXE `17.18.2` L3 镜像，8E+8Serial |
| IOL-L2 | cisco_ios_telnet | 同上 | docker，`17.18.2`，16E 全 up |
| IOL-XE | cisco_ios_telnet | 同上 | docker，`17.18.2`，8E |
| IOSv | cisco_ios_telnet | 同上 | qemu，`15.9(3)M12`，4 GiG（本机有 KVM，启动后 ~1 分钟到 CLI） |
| XRd | cisco_xr_telnet | show version / show ip int brief | `Version 24.4.1 LNT`，Mgmt+22 Gi 全表，**无分页器滞留**（device_types note 的宽 geometry 建议生效） |
| cEOS | gns3_arista_ceos_telnet | 同上 | `4.37.0F-51574443`（`% No IP capable interfaces` 为出厂态正常） |
| SRL | gns3_nokia_srl_telnet | show version / show interface brief | `v26.7.1-554-g78ed635f70a`，FACTORY prompt 正常，34 端口表 |
| cJunos | gns3_junos_telnet | show version / show interfaces terse | `26.2R1.7-EVO ptx10002-36qdd`，**驱动自动登录到 `admin@re0>`**（凭据走模板 default_username/password 节点字段） |

## 观察（一句话级）

- **上轮 M4（带密码登录 runner 挂）本轮未复现**：cJunos 出厂态凭据自动登录一次成功。
- IOSv 第二条命令回显与 prompt 粘连一处（`Routeshow ip interface brief`），输出表格完整，cosmetic。
- `GET /v3/netmiko/device_types`：白名单 8 类型（netmiko 4.8.0）；模板侧实际使用 6 种全覆盖；`gns3_huawei_telnet_ce`、`gns3_ruijie_telnet` 在白名单但服务器无对应模板。
- FortiGate 仍无标记（上轮定论的自定义 fortigate_telnet 从未落到本服务器模板），不在本轮范围。

## 结论

**12/12 ALL-GREEN，零缺陷。** template 模板标记 → node 继承 → MCP device 工具全链路复测通过；fields 白名单修复（netmiko_device_type + appliance_metadata）实测生效。

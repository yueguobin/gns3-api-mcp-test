# ios-telnet-dualstack-1214 轮报告（2026-12-14 晚）

7 个 `cisco_ios_telnet` 模板全用上，IPv4/IPv6 双栈 OSPF 路由拓扑，全程 MCP 接口（不读 server 源码），实测 `device_config_send` / `device_show_run`。

## 拓扑与编址

项目 `ios-telnet-dualstack-1214 = 482e02b4-af1c-40a2-942a-0cf30f3dbd4b`，console 5000-5007。

```
R1(7200)──Fa0/0────R2(3725)
   │Fa1/0            │Fa0/1
   │                 │
R5(IOSv)──Gi0/0─R4(IOL-XE)─e0/0──R3(IOU L3)
   │Gi0/2           │Gi0/0(R4)      │e0/2
   └───────SW1(IOU L2)──────────────┘
                │e0/2
           SW2(IOL-L2)──PC1(VPCS)
```

- 节点：R1 c7200 15.2(4)M11（slot1 补 PA-2FE-TX）、R2 c3725 12.4(15)T14、R3 IOU L3 17.18.2、R4 docker IOL-XE 17.18.2、R5 IOSv 15.9(3)M12 qemu、SW1 IOU L2、SW2 docker IOL-L2、PC1 VPCS
- 9 链路：环形骨干 5 条 /30 + fd00:0:XY::/64（10.0.12/23/34/45/51.0/30），L2 汇聚段 VLAN10 = 10.0.35.0/24 + fd00:0:35::/64（R3 e0/2=.3 gw、R5 Gi0/2=.5、PC1=.50，跨 SW1→SW2）
- Loopback0：10.255.0.1-5/32 + fd00:255::1-5/128；OSPFv2 process 1 + OSPFv3 process 1 area 0

## 结果矩阵（全绿）

| 验证项 | 结果 |
|---|---|
| device_show_run 就绪探针（show version） | 7/7 success（IOU/IOL 秒级，dynamips ~1min，IOSv ~4min） |
| device_config_send 推配置 | 5 路由器 + 2 交换机全落位（含 R5 开机后重推） |
| 接口回读 show ip/ipv6 int brief | 7/7 地址/状态与设计一致，R2 no shutdown 生效 |
| OSPFv2 邻接 | 6 组全 FULL（含 VLAN10 汇聚段 R3–R5） |
| OSPFv3 邻接 | 6 组全 FULL |
| 路由表 | v4 10.255.0.x/32 + 全部远端网段；v6 /128 + /64 全量 |
| loopback 跨环 ping v4 | R1↔R4、R1↔R5、R2↔R4、R3↔R1、R5↔R2 全 100%（4-20ms） |
| loopback 跨环 ping v6 | 同上全 100%（4-24ms） |
| PC1→gw 10.0.35.3 (v4) | 5/5 |
| PC1→10.255.0.1 穿 L2+OSPF (v4) | 5/5 ttl=254（SW2 故障前） |
| PC1→fd00:255::1 (v6, SLAAC 无手工配置) | 5/5（SW2 故障前）；SW2 拆除后直连 R3 复测 5/5 ttl=62 |
| **PC1 直连 R3 bisect 终局** | 同一 PC1 同一手动 v6 地址：直连 v4 网关/v6 网关 ND/v6 e2e 全 5/5；走 SW2 全断 → 问题钉死在 SW2↔PC1 NIO 路径 |
| write memory 落盘 | **7/7 全部经 device_config_send 内嵌 `["end","write memory"]` 完成**（SW2 实测 [OK] + startup-config 回读在；R1-R5+SW1 另有 node_console_exec 先行补做） |

## 问题清单

**已知设计验证（非缺陷，本轮在 cisco_ios_telnet 平台再次验证）**
1. `success=送达非采纳`：R3/R4 推送含设备拒收（`Bad mask /30`，我方编址错）仍报 success；7 台 `write memory` `% Invalid input` 也全报 success。真判据=回读/transcript 内设备报错。

**工具面**
2. ~~`device_config_send` 无 exec 命令通道~~ **修正：有 workaround，实测成立**——`config_commands` 列表内嵌 `["end", "write memory"]`：runner 开头进一次 conf t 后，列表中途 `end` 退回 exec，`write memory` 合法执行（SW2 实测 `Building configuration... [OK]`，startup-config 回读 hostname/vlan 均在；弹出的 NVRAM overwrite `[confirm]` 被正常吃掉不挂死）。裸传 `write memory`（不内嵌 end）才会 `% Invalid input`。
3. `node_update` 改 dynamips 属性须 `{"properties": {...}}` 包裹；裸传 `{"slot1": "PA-2FE-TX"}` **静默忽略**（响应 200、slot1 仍 null）。
4. ~~设备未就绪时推送~~ **修正：操作顺序问题，非工具缺陷**——正确工作流=先 `show version` 探就绪再推（其余 6 台均如此，全部干净落位）；R5 首推失败是我没探就绪就批量推（boot ~1min 时）。行为注记：失败由 netmiko 等 echo 超时如实报 failed，重推前回读对账即可。
5. transcript 回显截断/粘连（R2 `R2(`、R5 `R5(conf`、IOU/IOL 逐行双 echo + 空行）——cosmetic，配置全部实际落位。
6. `device_show_run` 允许 ping（含 source loopback0/repeat），可当只读行为探针用。

**平台/拓扑面**
7. **链路管道静默死亡 → 终局定案：docker-IOL 管道特有问题（IOU L2 替换实验钉死）**。首轮：docker IOL-L2 的 SW2↔PC1 双向黑洞而链路/端口/RSTP/MAC 表全"正常"（计数器 311 collisions + reliability 180/255 + 输入广播终生 1 个；抓包铁证 pcap/）。修复=删链重建**之后重启 VPCS**。复发：EXCESSCOLL 再现 + v6 ND 断 + v4 ARP 到 SVI 断。排除法：同一台 PC1、同一手动 v6 地址——直连 R3 e0/2 全 5/5（PC1 栈无问题）；**同拓扑同配置把 SW2 换成 Cisco IOU L2（qemu iou）后全绿**（SVI v4/v6、过路 v4/v6、e2e 全 5/5，SW2 口 0 collisions/0 errors/reliability 255，OSPFv2+v3 VLAN10 邻接恢复）。**问题钉死在 docker-IOL 管道（iol-runner unix-socket NIO ↔ VPCS），IOU-L2 qemu 路径干净**。终态=原设计拓扑全恢复：SW2=新 IOU L2 节点（66cc54cb，SVI 10.0.35.2/fd00:0:35::2，已 wr），旧 docker IOL-L2 已删。
8. ~~VPCS 手工 ip6 语法~~ **修正：我方命令错误**——VPCS 无 `ip6` 命令，IPv6 复用 `ip`（地址带冒号即走 v6 分支）：`ip fd00:0:35::50/64` 静态、`ip auto` SLAAC（RS 等 RA）、`show ipv6` 查看、`clear ipv6` 清 v6（`clear ip` 只清 v4）、`clear neighbor` 清 ND。用户给出源码级语法佐证（command6.c）。
9. R2–R3 CDP duplex mismatch（dynamips Fa 半双工默认），无实际影响。IOU/IOL 不支持 `show interfaces counters` 简写（空输出），须单接口 `show interfaces ethernet0/x`。

**回显现象（降级为观察，非问题）**
- 形态 A（dynamips/IOSv 提示符碎片如 `R2(`）：间歇性，复现实验未再现；配置全部实际落位，纯 transcript 展示层。
- 形态 B（IOU/IOL 提示符双份）：netmiko 执行默认补发回车、每回车多一提示符回显，正常发送行为。
- 原始逐字数据+复现实验：`transcripts-evidence.md`。

**我方过程错误（如实记）**
- /30 编址把路由器号当主机位（10.0.23.3/.34.3/.34.4/.45.4 落在广播/网络址）→ 设备正确拒收，改 .1/.2 方案
- Loopback0 漏配 `ip ospf 1 area 0` → v4 loopback 互 ping 0%（v6 正常，对照定位）
- PC1 重启顺序错误（先重启后重建链路）→ 修复晚一轮

## 留证

- pcaps：`out/ios-telnet-dualstack-1214/pcap/{sw2-pc1,sw1-sw2}.pcap`
- 项目保留：`ios-telnet-dualstack-1214`（全部节点 running，R1-R5+SW1 已 wr 落盘）

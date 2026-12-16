# docker IOL-L2 二层网络轮报告（2026-12-16）

项目 `iol-l2-docker-1216 = 57fe17d8`（保留，节点 3×docker IOL-L2 + 2×VPCS，全 wr 持久化）
MCP-only 测试；pcap 证据在本目录。

## 拓扑

```
PC1(VPCS) —L1— SW1 —L2(trunk)— SW2 —L3(trunk)— SW3 —L4— PC2(VPCS)
```

- 镜像 `iol-xe/ioll2-xe:17-18-02`，模板 Cisco IOL-L2（docker, netmiko=cisco_ios_telnet）
- 四条链路全部 kernel datapath=true（anchor TAP + per-link bridge，非 relay）
- VLAN10（PC1/PC2 access + 三台 SVI 10.0.0.1/2/3）、VLAN20（三台 SVI 20.0.0.1/2/3），
  互联口 dot1q trunk allowed 10,20

## 测试结果

### 功能项（首发全绿）

| 编号 | 测试项 | 结果 |
|---|---|---|
| 测试1 | docker-IOL↔VPCS 相邻（PC1→SW1 SVI）首发 | PASS 4/5（首包 ARP，良性） |
| 测试2 | docker-IOL↔docker-IOL 相邻（SW1→SW2/SW3 SVI）首发 | PASS 4/5 |
| 测试3 | 端到端 VPCS↔3×IOL↔VPCS（PC1→PC2）首发 | PASS 5/5，1.5–2.5ms |
| 测试4 | 反向跨 3 台（PC2→SW1 SVI）首发 | PASS 4/5 |
| 测试5 | VLAN10 端到端过 trunk（PC1→PC2） | PASS 5/5 |
| 测试6 | VLAN20 跨 trunk（SW1→20.0.0.2 / 20.0.0.3） | PASS（首包 ARP） |
| 测试7 | VLAN L2 隔离 | PASS：PC1 ARP 表无 VLAN20 条目（20.0.0.1 走 L3 网关——该镜像默认 ip routing，属正常跨 VLAN 路由非泄漏）；SW1 VLAN20 MAC 表无 PC1 MAC，PC2 MAC 经 trunk 正确 learned |
| 测试8 | trunk 抓包基线（L3 活态） | PASS：双向 RSTP BPDU/CDP/DTP/ARP/ICMP 全可见（113 帧） |

模板注意：IOL-L2 镜像 trunk 需先 `switchport trunk encapsulation dot1q`（封装默认 Auto，直接 mode trunk 被拒）。

### 问题复现项（两次死亡 + 一次部分恢复）

| 编号 | 测试项 | 结果 |
|---|---|---|
| 测试9 | 批量并发抓包 L1+L2 后立即压测 | **FAIL**：fabric 全断（PC1/PC2 ARP 无应答、SW1→SW3 0/3、SW2→SW3 0/3），停抓包不自愈，三台 IOL 全部 stop/start 后恢复 |
| 测试10 | 同操作重放（批量抓包 L1+L2） | PASS——未复现，触发非确定性 |
| 测试11 | 单链路抓包 L3 / L1 各一次 | PASS——未复现 |
| 测试12 | 连续 3 轮抓包 start→ping→stop | PASS——未复现 |
| 测试13 | 链路 churn（L1 删→重建，VPCS 不重启） | PASS 立即恢复 3/3（本轮 kernel datapath 下 VPCS 重绑问题未现） |
| 测试14 | 收尾矩阵（第 3 轮 capture stop 后数秒） | **FAIL 复发**：全 fabric 再死；中途回光返照 1/3（PC1→SVI seq1 通 seq2/3 断） |
| 测试15 | 死态解剖 | 见下节 |

### 死态解剖（两次死亡同签名，pcap+计数器双证据）

- **出方向单侧堵死**：PC1 帧持续到达 IOL 入方向（input 计数增长、L1 抓包可见 PC1 ARP/echo），IOL 不回；
  SW1 的 STP BPDU/CDP 死态期间仍在流（tap 仍在桥内、ubridge 转发仍在）→ 断点在 **IOL 容器内出方向
  （IOS→iol-runner/netiomux→cNN.sock→ubridge 读端）**，非内核桥/TAP 成员关系
- **IOS 侧发送失败计数**：SW1 e0/0 reliability 255→206/255、0→65 collisions；SW2 e0/1 reliability→148/255、384 collisions。
  12-14 轮历史先兆三件套（collisions 累积 + EXCESSCOLL + reliability 掉档）完整复现
- **三台 IOL 同时死亡**、VPCS 两台全程无辜（发包/接收/存活全正常）
- **治愈仅限 IOL 节点 stop/start**（重建 unix socket 对 + ubridge 端口桥）；停抓包、等待、（12-14 轮的）重启 VPCS 均不能治愈
- 空口 EXCESSCOLL 日志（e3/3/e2/1/e2/0 漂移）为镜像固有噪音，与健康态共存，非死亡证据；
  上游 stock IOU-L2 base config 有 logging discriminator 压制它，iol-xe-base.txt 没有

## 根因分析（代码级，两个只读侦查 agent 结论 + 行为学验证）

### 为什么只有 docker IOL-L2 有这个问题（用户观察的架构级解释）

GNS3 docker 节点两条数据面：
- **普通 docker NOS**（cEOS/FRR/SRL/XRd…）：UDP NIO 直挂容器 veth，无 TAP、无 unix socket——免疫本病
- **IOL-runner docker**（仅此家）：iol-runner（CML 闭源）每接口暴露一对 AF_UNIX SOCK_DGRAM socket
  （sNN/cNN.sock，裸以太帧一帧一 datagram），uBridge 端口桥 = [unix NIO ↔ UDP 或 ↔ TAP anchor]。
  **只有它存在"socket 读端停摆→队列满→发送方 ENOBUFS"这一死法**，且一死 IOS 就计 collisions

### 死因链（证据强度分层）

- 实测钉死：死态=IOL 出方向堵、入方向活、collisions 累积、三节点同时、仅 restart 可愈
- 代码定案（iol_docker_vm.py / vendor_docker_vm.py / ubridge.c）：unix NIO = bind cNN.sock 收、sendto sNN.sock 发；
  bridge stop 后容器帧在 socket 排队；ENOBUFS 丢帧容忍；update 路径明确"不重挂、不重查桥成员"
- 待现场验证（下次死亡时在宿主机执行，两分钟定案）：
  1. `ss -xp | grep unixio` —— 看 cNN.sock 的 Recv-Q 是否爆满（=读端停摆实锤）还是读端消失（=ubridge 死）
  2. `ls /sys/class/net/gx*/brif; nmcli device status` —— 排查 gns3-server 已档案的
     NetworkManager TAP-release bug 家族（docs/bugs/networkmanager-tap-release.md：
     外部 netlink 事件→NM assumption recheck→anchor 静默离桥，"frames drop while API stays green"）
     ※ 死态 BPDU 仍过桥一事与"离桥"矛盾，NM 论降级为伴生/部分解释
  3. 触发共现：两次死亡都发生在 link_capture_start/stop（promisc±1 = netlink 事件）数秒内，
     但 6 次其他抓包事件全部无害——非确定性，符合 NM/内核状态机时序依赖

### 上游可报问题（gns3-server 3.1 分支）

1. kernel datapath + IOL：fabric 级静默黑洞，无日志、无自愈、控制面全绿（本轮两次完整复现 + pcap 证据）
2. e2e 回归缺口：tests/e2e/test_iol_docker_kernel_datapath.py 抓包窗口内 ping 无 assert、停抓后无 ping 检查
3. iol-xe-base.txt 缺 EXCESSCOLL logging discriminator（stock IOU-L2 base config 有），噪音日志误导排障
   （collisions/reliability 是真信号，空口 EXCESSCOLL 是假信号）

### 差分实验：docker IOL-XE（L3）对照（测试16-17）

用户提问"两者都走 AF_UNIX，为什么只有 L2 发病"。验证：

| 编号 | 测试项 | 结果 |
|---|---|---|
| 测试16 | IOL-XE 同路径确认 + 入网 | 代码实锤：cisco-iol-xe.gns3a 与 cisco-iol-l2.gns3a 均带 `GNS3_IOL_RUNNER=1`，同一 IOLDockerVM 类、同一 sNN/cNN.sock 通路。R1（iol-xe:17-18-02）入 fabric（SW2 e0/2 access VLAN10 ↔ R1 e0/0 10.0.0.4/24）：SW1→R1 2/3、R1→PC1 4/5 全绿 |
| 测试17 | 同款挑衅差分（批量抓包 新链路+L1 × 2 轮 + 负载 ping 20/20×2） | **R1 两轮全程 255/255、0 collisions**；本轮 L2 也未死（触发非确定性：本会话 2 次死亡均自发，4 次挑衅 0 死）。"L3 免疫"是强指向非实锤 |

差分解读（推断，标注为非实测结论）：病根同源（同一 socket 通路），发病概率差异来自**流量画像**——
L2 常驻 PVST 每 VLAN 每 2s BPDU + CDP/DTP + 广播/未知单播泛洪放大（交换机复制帧，路由器丢帧），
读端瞬态停摆时 L2 的发射压力把 SOCK_DGRAM 队列推到爆（IOS 发送失败计入 collisions），
L3 常驻流量低一个量级、无泛洪放大，队列在填满前随读端恢复而自愈。
旁证：同一死亡窗口 SW2 e0/1 积 384 collisions > SW1 e0/0 积 65（TX 量大的口死得重）。

### 死亡 #3 与宿主机法证（用户批准只读探针，定案级证据）

死亡 #3 在**约 4 分钟纯空闲期**自发爆发（无抓包/无配置/无链路操作），打破"抓包 netlink 事件共现"规律——
3 次死亡（14:36 批量抓包后 / 15:00 capture stop 后 / ~15:19 纯空闲）证明触发与抓包无关，随时可发。

宿主机只读取证（死亡态现场），**六层全部无罪**：

| 层 | 检查 | 死态结果 |
|---|---|---|
| NetworkManager | nmcli device status | 全部 gx/gp TAP `unmanaged/disconnected`，从未被 NM 管理——TAP-release 论**出局** |
| 内核桥 | /sys/class/net/gns3*/brif | 5 桥成员完整（每链路两端 anchor 都在） |
| ubridge 进程 | ps | 3 死节点 + R1 + 2 VPCS 全部存活 |
| 端口桥 | ubridge 控制台 `bridge show` | SW1 bridge0/bridge0_1 **running**，unix↔tap NIO 结构正确（与健康 R1 逐字一致） |
| cNN.sock 队列 | ss -a -A unix | 连通口 Recv-Q=0（无积压——IOS 根本没吐帧）；空闲口恒定 60B（单帧陈货，良性） |
| socket 文件 | ls unixio | s/c 文件死活两态完全一致 |

**容器内黑盒（iol-runner netiomux）定案**：
- 死亡 #3 纯空闲 14s 抓包 **0 帧**——SW1 连每 2s 必发的 STP BPDU 都不再外吐（死亡 #2 时 BPDU 仍在流=部分停；#3=全停）
- SW1 console 全程可用（show/ping 正常响应）——IOS 进程活着，只有数据腿死
- runner 自证 `process.log`：16 个 netiomux 启动后**零日志零错误**——纯静默内部停摆，未走任何错误路径
- console.log：IOS 每 30.03s 精确刷 EXCESSCOLL——TX 重试在驱动层失败计为 collisions（SW2 e0/0 死态 523/129）
  ⚠️ 追记（死亡#4 后）：EXCESSCOLL 节奏**不是死亡标记**——第 4 incarnation 从开机第 1 分钟起就 30s 一条，
  当时 fabric 是绿的；节拍因 incarnation 而异（#1/#2 不规则 1-2min，#3/#4 精确 30s），与死亡无因果关系
- 死亡 #4：15:31 重启后死于 15:31-16:15 之间（期间无探针，时刻无法收窄）；fabric 四个 incarnation 全部死亡，
  寿命 12-45 分钟——从未长期存活
- 三台独立 runner 进程**同时**停摆 + 仅全节点重启可愈——共享因素只剩宿主内核与 runner 二进制本身

### 最终结论

**根因：iol-runner（CML 闭源组件）netiomux 数据面线程静默停摆**，GNS3/uBridge/内核/NM 全链路无辜。
IOS 的 L2 常驻发射（BPDU/CDP/泛洪）在停摆后不断重试，失败被 IOS 驱动计为 collisions（reliability 掉档）——
这就是 12-14 轮"collisions 累积+EXCESSCOLL+reliability 掉档"先兆三件套的真实含义。
触发条件未知（非抓包、非 NM、非内核态），无自愈，仅 IOL 节点重启可愈。

**"为什么只有 docker IOL-L2 发病"最终答案（三层叠加）**：
1. 架构层：全部 docker NOS 中只有 IOL-runner 家走 AF_UNIX socket 对数据面（L2/L3 都走），其他 docker=UDP/veth 免疫
2. 差分层：同机制下本轮 R1（iol-xe L3）全程干净（同挑衅 2 轮 0 collision）而 3 台 L2 各死 3 次——直接差分；
   L3 是否真免疫仍需更长观察（n=1，触发不可强制）
3. 流量画像（推断）：L2 的 PVST/CDP/泛洪放大提供持续 TX 压力，可能更易触发/更快显形 netiomux 停摆

### 可行动项

1. **规避**：fabric 空闲期也可能死亡；重要演示/长时间实验前先全 fabric ping 一遍；死亡后三台 IOL stop/start 一分钟内恢复
2. **上游可报**（gns3-server 3.1 + CML）：iol-runner netiomux 静默停摆（附 process.log 零证据+死态六层排查+pcap）；
   e2e 抓包窗口 ping 无 assert 缺口；iol-xe-base.txt 补 EXCESSCOLL discriminator
3. **自愈思路**（server 侧，未实施）：周期性链路探活（如每 30s 的 BPDU 计数核对）检测到停摆自动 restart 节点

### Soak 确认实验（死亡 #5）：候选配方升级为经验配方

方法：重启三台 IOL-L2（incarnation 5，socket 绑定 18:05:03）后，PC1 连续长 ping `ping 10.0.0.22 -c 280`
逐轮覆盖，grep 只取 timeout 行（无输出=全绿），死亡时刻精确到秒。

| 轮次 | 覆盖窗口（本地时刻） | 节点 uptime | 结果 |
|---|---|---|---|
| 1 | 18:06:16–18:11:11 | ~3–8 min | 280/280 全绿 |
| 2 | 18:11:25–18:16:10 | ~8.5–13.5 min | 280/280 全绿 |
| 3 | 18:16:34–18:21:19 | ~13.5–18 min | **seq 1–169 绿，seq 170 起 62 连超时** |

**死亡 #5 = 18:19:24±2s，uptime ≈ 14.4–16.5 min——正中预测窗口**。

四次死亡 uptime 汇总：#1≈14.5 min、#2≈12–14 min、#3≈12–13 min、#5≈14.4–16.5 min（#4 落 0–45 min 无约束）。
**4/4 落在启动后 11–17 分钟带内；<13.5 分钟的观测全部存活；fabric 五个 incarnation 无一幸存。**

### 最终复现步骤（经验配方，n=4 确认 + 第 5 次待复验）

1. 建任意 docker IOL-L2 拓扑（≥2 节点即可），启动
2. **等待 15 分钟**（空闲或有流量均可——死亡 #1 有抓包、#3 纯空闲、#5 有持续 ping，与操作无关）
3. ping → 预期全断；按"死亡确认清单"定案（console 活 / collisions 涨 / 空闲抓包零帧）
4. 重启三台 IOL 恢复；时钟重置后 ~15 分钟会再次死亡

注：窗口边界未精测（存活观测最远 13.5 min，死亡最近 12 min），粗略带 **11–17 min**；
操作独立性已证（抓包/空闲/长 ping 三种状态下都死过）。

### 判别实验（吸收布线 + L2/L3 双 soak）：诱因定案 = 空闲口 socket 无人读

**假设**：netiomux fabric 因"接口 socket 无读者"而 wedge（GNS3 ubridge 只接有链路的口，
空闲口 cNN.sock 上恒停 60 字节陈货帧；CML/containerlab 侧全部端口有常驻读者，故不发病/发病形态不同）。

**方法**：48 个空闲口全部吸收——24 个哑 builtin switch（ABSB-01..24），每对跨节点端口一个专属 VLAN
（999–1022，VLAN1002–1005 是 IOS 默认 FDDI/TR VLAN 会致端口 inactive，已避开改用 1023–1026），
每对隔离广播域防自环；R1 路由口直连无需 VLAN。SW1/2/3 + R1 全部重启（T0=21:19:36），
双通道长 ping 各 5 轮 ×280 探针（PC1→PC2 走 L2 fabric，R1→PC1 走 L3→fabric）。

**结果**：

| 轮次 | uptime | PC1→PC2 (L2) | R1→PC1 (L3) |
|---|---|---|---|
| 1 | 4–9 min | 280/280 绿 | 280/280 绿 |
| 2 | 11–16 min（**历史死亡窗口核心**） | **280/280 绿** | **280/280 绿** |
| 3 | 16–21 min（越过窗口上沿） | 280/280 绿 | 280/280 绿 |
| 4 | 21–26 min | 280/280 绿 | 280/280 绿 |
| 5 | 26–31 min | 280/280 绿 | 280/280 绿 |

**2800/2800 零失败。历史四次死亡全部落在的 11–17 分钟带，这次被完整活着穿过。**

**机制验证**：吸收布线后 SW1 全部 cNN.sock Recv-Q 归零（此前每个空闲口恒停 60 字节）——每个 socket 都有读者了。

### 最终结论（行为级定案）

- **诱因 = 空闲（无链路）接口的 netiomux socket 无人读**，fabric 内部积压 → ~15 分钟（定时器/GC，黑盒内部机制）
  → 全节点所有口静默停摆。.socket 有读者即不发病。
- **剂量效应**：L2（16 口 14 个无人读）~15 分钟死；R1 L3（8 口 7 个无人读）6 小时未死（旧态，隔离性测试被 L2 死亡污染，
  仅作参考）；0 个无人读 → L2+L3 双双 31 分钟满载零丢失。与"只有 L2 显形"的用户观察吻合。
- **CML/containerlab 不发病的解释（推断，自洽）**：CML 转发机制与 iouyap（containerlab）为**全部**接口端口提供常驻读者
  （不区分是否连线），无"无人读 socket"条件；GNS3 ubridge 按需只读有链路口——这是 GNS3 侧独有的发病条件。
  containerlab#3422 的"单口写错误杀全节点"是同一 fabric 对读者异常的另一种敏感表现。
- **workaround（立即可用）**：①不用的口全部接哑 switch 吸收；②或建节点时按需减 adapter 数
  （iol 模板支持停机改 adapter，每 adapter=4 口）；③收到死亡按 runbook restart 即愈。
- 残余黑盒：netiomux 内部为何无人读会在 ~15 分钟触发全停（定时器/GC/计数器？）——需 Cisco 从源码/符号定位。

## 证据文件（本目录）

- `l1-pc1-sw1.pcap` / `l2-sw1-sw2.pcap` —— 死亡#1 期间：L1 见 PC1 ARP 无 SW1 应答；L2 零帧（无 BPDU）
- `l3-sw2-sw3.pcap` —— 活态基线：双向 BPDU/CDP/ARP/ICMP 113 帧
- `dead-l1-pc1-sw1.pcap` —— 死亡#2：SW1 BPDU/CDP 持续、ARP+echo seq1 正常、seq2/3 无应答（半通实锤）
- `dead-l3-sw2-sw3.pcap` —— 死亡#2：BPDU 仍流、ping 数据帧黑洞
- `dead3-l1-idle.pcap` —— 死亡#3 纯空闲 14s：**0 帧**（BPDU 都没了=全停，#2=部分停的对照）

## Console quirks（docker IOL telnet）

- 新会话首条命令偶发被协商字节吞掉（输出只剩提示符/日志行）——命令前加空行或直接重发
- 每次 console_exec 只稳定回显第一条命令的输出，多命令需逐条发

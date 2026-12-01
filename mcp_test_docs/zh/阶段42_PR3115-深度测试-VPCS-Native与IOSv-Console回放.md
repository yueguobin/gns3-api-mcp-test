# GNS3 PR 3115 Startup Configurations 深度测试报告(阶段 42)

| 项 | 内容 |
|---|---|
| 测试日期 | 2026-12-01 00:40–01:10 |
| 被测对象 | 同阶段 41 部署不变:VM21 gns3-server **3.1.0.dev8**(PR #3115,分支 `pr-3115-startup-configs`)× 本次新增两节点:VPCS PC1 / QEMU CiscoIOSv-2(**无 profile**) |
| 测试范围 | 冒烟(阶段 41)未覆盖的两条路径补全:① VPCS native 交付全链 + native 平台普通 restart 保留语义;② QEMU **console 回放型**交付(无 boot media profile,Netmiko 回放)——boot 触发路径与 live apply 触发路径分开验证 |
| 测试方式 | 黑盒 API 冒烟(同阶段 41):curl controller REST + raw socket telnet console 验证 + paramiko SSH(gns3/gns3)登 VM21 做进程/内核级环境核验;根因分析处标注源码佐证行号 |
| 结果标记 | **测试 1–4、7、8 通过;测试 5、6 为环境性超时(机制环节全过,已定案外归因)**。新增 1 个 PR 反馈点(回放 deadline 模型),修正阶段 41 的 1 个反馈点表述(details 在 node-status 层存在),见 §3 |

与阶段 41 的关系:阶段 41 冒烟四平台各走一条交付路径(IOU/Dynamips/FRR=native 文件,IOSv=boot media)。本阶段补齐:**VPCS**(第 5 种引擎 native)与 **IOSv console 回放**(三种交付方式中唯一完全没跑过的)。

## 0. 测试环境(增量)

### 0.1 复用环境

项目 `pr3115-smoke`(`c0d5612c`)沿用,Smoke-Set(`fbf0d7bb`)沿用。本阶段开始时文档状态:revision 15 / selection_revision 6,selections 中 IOU1/R1/CiscoIOSv-1/FRRDocker-1 四节点显式分配 Smoke-Set;测试终态 **revision 18 / selection_revision 7**。

### 0.2 新增节点

| 节点名 | 类型 | 模板 | node_id 前 8 位 | console | 交付路径 |
|---|---|---|---|---|---|
| PC1 | vpcs | VPCS(`52136454`) | `48b9f41e` | 5000 telnet | native(`startup.vpc`) |
| CiscoIOSv-2 | qemu | Cisco IOSv(`26c869c4`,与 IOSv-1 同模板) | `472c2a20` | 5005 telnet | **console 回放**(`netmiko_device_type=cisco_ios_telnet`,`startup_media_profile` 无) |

交付方式判定(源码佐证 `gns3server/controller/configurations.py:192`):`method = "media" if profile_id else "native" if native_engine or driver in FILE_TYPES else "console"` —— IOSv-2 qemu 无 profile + netmiko 驱动 ⇒ console。

### 0.3 环境核验(本阶段关键发现,SSH 实测)

- **VM21 无 `/dev/kvm`**(`ls /dev/kvm` → No such file or directory)⇒ 全部 QEMU 节点跑 **TCG 纯模拟**(qemu 进程命令行 `-machine q35`,无 accel 参数,`/proc/<pid>/cmdline` 实测)。
- IOSv **TCG 冷启动实测 ~13 分钟** 到 `Router#` 提示符(`show version` uptime=13 minutes 为证;IOS 内部时钟 +80s 即 `SIGNATURE_VERIFIED`,后续 TCG 解压/初始化占绝大部分时长)。
- 阶段 41 的 IOSv-1(同模板、同 TCG)冒烟能过是因为走 **boot media 路径**(compute 挂 FAT 盘后不干预,无等待时限概念);console 回放路径在本机首次暴露该环境约束,见 §3.1。

## 1. 测试项结果总表

| 测试项 | 内容 | 结果 |
|---|---|---|
| 测试1 | VPCS PC1 native 全链:console 配置+`save`→capture→启用→DIFF→wipe→start→guest 运行态验证 | ✓ guest `10.99.99.1/24 GW 10.99.99.254` = entry 内容,DIFF 值未出现 |
| 测试2 | 无 selection 节点默认跟随项目 `selected` set 路径(PC1 全程未做显式分配) | ✓ 交付成功,与显式 selections 路径互补 |
| 测试3 | native 平台普通 restart 保留语义(DIFF→stop→start,不 wipe) | ✓ 自存状态保留;`saved_state_kept` 状态仅 media 路径记录,见 §3.3 |
| 测试4 | IOSv-2 console 回放前置:entry 注入(doc revision 17→18)+ 显式 selection(6→7,`without_startup=[]`) | ✓ |
| 测试5 | boot 触发 startup console 回放:wipe→start→`waiting_for_console`→~11.5 min 后 `configuration_apply_timeout` | △ 机制环节(wipe/分配/独占 lease/readiness 监控/超时上报)全部工作;超时系 TCG boot 超过 deadline,见 §3.1 |
| 测试6 | 超时根因定案:deadline 模型 vs TCG boot 时长 | △ 已定案:`restore_deadline` 硬顶 600 s(源码佐证)内含 boot 等待,TCG ~13 min 必然超时 |
| 测试7 | live apply 触发路径补位:guest factory `Router#` 基线→apply→console 三重验证 | ✓ **15 秒** `configuration_apply_accepted`;prompt/running/banners/`wr` 全对 |
| 测试8 | 失败上下文与状态命名空间:node-status 层 vs job 层 | ✓ timeout 的 `phase`+`device_error` 在 node-status 层落地(修正阶段 41 反馈点表述),见 §3.4 |

## 2. 过程记录

### 2.1 VPCS PC1 native 全链(测试 1–3)

**配置与 capture**(PC1 started,console 5000):

1. console:`ip 10.99.99.1/24 10.99.99.254` → `save` → `Saving startup configuration to startup.vpc`;`show ip` 确认 `10.99.99.1/24 GATEWAY 10.99.99.254`。
2. 文件 API `GET .../nodes/PC1/files` 列出 `startup.vpc`(45 B),`GET .../files/startup.vpc` 内容 `set pcname PC1\nip 10.99.99.1 10.99.99.254 24` ✓。
3. `POST /startup-configurations/capture {set_id: Smoke-Set, node_ids:[PC1]}` → 202 job(`8b7a7245`)→ 终态 `captured`;doc revision 15→16。
4. **capture 生成的新 entry `enabled:false`**(再次确认阶段 41 测试 8 已记录的默认值行为);经文档级 `PUT /startup-configurations` 整文档替换启用 → revision 17。

**DIFF 与 wipe**:

5. DIFF:console `ip 10.1.1.1/24` + `save`(gateway 字段同时被清,与 entry 双字段相异)→ `startup.vpc` 实测变为 `ip 10.1.1.1 24`。首次尝试曾失败:`ip` 命令的 duplicate-address 检查需 4–6 s,紧跟的 `save` 抢跑存下旧值(§4 坑 7)。
6. `POST .../wipe {node_ids:[PC1]}` → `{"nodes":{...:"wiped"}, "stopped":[PC1]}` —— **运行中 wipe 自动 stop** ✓;`startup.vpc` → 404 ✓。

**交付验证**(wipe 后第一次 start):

7. start → `startup.vpc` 立即还原为 entry 内容(`ip 10.99.99.1 10.99.99.254 24`,非 DIFF 值);journal `.startup-runtime.json` = `{"generation":1,"state":"initialized"}`;status 端点 `{"status":"applied","set_id":"fbf0d7bb…"}`。
8. console `show ip` → **`IP/MASK 10.99.99.1/24 GATEWAY 10.99.99.254`** —— guest 运行态 = entry 交付,DIFF 值未出现 ✓。

**默认跟随路径(测试 2)**:PC1 全程未做任何 selection 分配,交付取的是项目 `selected` set(Smoke-Set)中按 node_id 键入的 entry——无显式分配时跟随 selected set 的语义(源码佐证 `effective_entry`)黑盒实证 ✓。与阶段 41 四节点(显式 selections)互补覆盖两种分配方式。

**普通 restart 保留语义(测试 3)**:

9. 再次 DIFF:`ip 10.77.77.1/24` + `save`(文件+`show ip` 双确认)→ stop → start(**不 wipe**)→ `startup.vpc` 仍是自存的 `ip 10.77.77.1 24`,guest 运行态 `10.77.77.1/24` ✓ —— 设备自存状态保留,entry 未被重灌。
10. status 端点仍显 `applied`(未变 `saved_state_kept`)—— 语义定案见 §3.3。

### 2.2 IOSv-2 console 回放(测试 4–8)

**前置(测试 4)**:

1. 文档级 PUT:复制 IOSv-1 的 `SMOKE-IOSV` entry(`device_type=cisco_ios_telnet`)到 Smoke-Set 中 **IOSv-2 的 node_id 键**,`enabled:true` → revision 17→18。
2. 显式分配:`PUT .../selections {"revision":6,"node_ids":[IOSv-2],"selection":{"kind":"set","set_id":…}}` → `{"revision":7,…,"without_startup":[]}` —— 空 `without_startup` 即"entry 有效、将交付"的信号 ✓。

**boot 触发(测试 5,△)**:

3. wipe(`wiped`,无 stopped——节点本就 stopped)→ start(00:47:18)。
4. status 轮询(全程**零 console 接触**,15 s 间隔):`waiting_for_console` 持续 ~11.5 min → 00:58:30 前后翻转为:

```json
{"status":"configuration_apply_timeout","set_id":"fbf0d7bb…","phase":"ready",
 "device_error":"*Nov 30 16:48:48.322: %PNP-6-PNP_DISCOVERY_STOPPED: PnP Discovery stopped (Startup Config Present) | *Nov 30 16:48:58.216: %PLATFORM-5-SIGNATURE_VERIFIED: Image <masked> passed code signing verification"}
```

5. 超时后(01:00 前后)console 探针:guest 已到 `Router#`(`uptime is 13 minutes`),factory 状态完好——回放确实没发生,超时判定正确。
6. 定案:§3.1。

**live apply 补位(测试 7,✓)**:

7. guest factory `Router#` 正好构成天然 DIFF 基线。`POST /nodes/IOSv-2/configuration-apply {set_id, revision:18}` → 202 job → **15 秒**(01:01:37→01:01:52)终态 `finished` / `configuration_apply_accepted`。
8. console 三重验证(apply 结束后):提示符 `Router#`→**`SMOKE-IOSV#`**;`show running-config | include hostname|^banner` → `hostname SMOKE-IOSV` + **三个 banner(exec/incoming/login)全部进 running**——entry 中多行 `^C` banner 被 Netmiko 回放正确处理;`show startup-config | include hostname` → `hostname SMOKE-IOSV` —— live apply **同时完成了 write memory**(running+startup 双落)✓。
9. 读回校验归属(源码佐证 `controller/configurations.py:567` 注释):**只有 startup replay 做读回,live apply 不读回**——IOSv 的读回校验因 §3.1 环境约束未跑成,如实标注为本阶段未覆盖。

## 3. 异常定案

### 3.1 boot 触发回放 `configuration_apply_timeout`(测试 5/6)——环境性

- **现象**:wipe+start 后 `waiting_for_console` ~11.5 min 超时;guest 实际在 ~13 min 时到 `Router#`。
- **根因链(每环有实测证据)**:
  1. VM21 **无 `/dev/kvm`**(SSH `ls` 实证)⇒ QEMU 纯 TCG(进程命令行无 accel);
  2. IOSv TCG 冷启动 ~13 min(IOS 内部 +80s 过签名验证后,TCG 解压/初始化占 ~11 min;guest uptime 实证);
  3. startup 回放的等待时限 `restore_deadline = min(600, max(120, restore_seconds+10))` **硬顶 600 s 且内含 boot 等待**(源码佐证 `gns3server/compute/configurations.py:78-80`;实测超时发生在 launch 后 ~11.5 min,与 600 s+轮询间隔吻合)⇒ 本机 TCG boot 必然超时。
- **机制侧全部正常**:wipe/entry/selection(`without_startup=[]`)/独占 console lease/waiting_for_console→超时翻转/超时上下文上报,每个环节都有正确观测;超时后 guest factory 状态完好,无半灌状态。
- **与阶段 41 的对照**:IOSv-1 同模板同 TCG,冒烟走 boot media 路径(compute 挂盘后不干预、无时限),所以未暴露。
- **可反馈 PR 作者(新增)**:startup console replay 的 deadline 模型只按配置行数估算(4 s/行,封顶 600 s),未给 guest boot 留独立余量——慢启动平台(KVM 缺失/镜像重)在 boot 触发路径会**结构性必然超时**。建议 boot 等待与回放执行分段计时,或 deadline 可配。

### 3.2 (无 PR 缺陷)

本阶段未发现任何 PR 功能缺陷;测试 5 的超时为环境约束下 deadline 模型的健壮性问题(上节),不构成功能错误。

### 3.3 `saved_state_kept` 状态归属说明(测试 3)

native 平台普通 restart:自存状态确实保留(文件与 guest 运行态双实证),但 status **仍显上次交付的 `applied`**,不会翻成 `saved_state_kept`。源码佐证(`controller/configurations.py:523`):`saved_state_kept` 只在 **media 交付路径**(`stage_media`,guest 已运行且 entry digest 变化时)记录;native 路径 journal 非 pending 状态时静默 `return None`(文件不动、状态不更新)。语义正确,属状态记录口径差异,不算缺陷——但测试时若以"native restart 后应见 `saved_state_kept`"为预期会误判,记录备查。

### 3.4 失败上下文命名空间(测试 8)——修正阶段 41 反馈点表述

- **node-status 层**(`GET /startup-configurations/status` 的 `nodes[id]`):startup replay 超时时带完整上下文 `{"status","set_id","phase":"ready","device_error":"…"(经 mask)}` —— **文档承诺的 details 在这一层是兑现的**。
- **job 层**:`jobs[]` 的 `nodes[id]` 仍是裸字符串(`configuration_apply_timeout`/`configuration_apply_accepted`),无上下文对象。
- 阶段 41 的反馈点(§"apply 失败/超时时 job 缺 details")据此细化为:**job 层缺上下文,node-status 层已有**。live apply 的结果也只落 job 层(`configuration_apply_accepted`),不覆盖 node-status 层的旧值(本次 IOSv-2 node 层仍显旧 timeout,job 层 accepted)——两命名空间独立,排障时两层都要看。

## 4. API/操作坑清单(本阶段增量)

| # | 坑 | 说明 |
|---|---|---|
| 1 | capture 新建 entry 默认 `enabled:false` | 与阶段 41 一致;交付前必须经文档级 PUT 启用 |
| 2 | 追加/修改 entry 只能走 `PUT /startup-configurations` 整文档替换 | entry 内嵌于 `ConfigurationSet.nodes`(按 node_id 键控的 dict),无单 entry 端点;受文档 revision 乐观锁门控 |
| 3 | PUT 文档可省略 `selections`/`selection_revision` | 两者同为 None 即可;服务端保留现有分配(default_selection_changes 路径),不会误清 |
| 4 | delivery method 三分支判定 | `media`(qemu 有 profile)> `native`(native 引擎或文件型 driver)> `console`(其余,依 `netmiko_device_type`);一个 qemu 节点摘不掉 profile 时换 delivery 方式的唯一办法是新建节点(阶段 41 坑的机制解释) |
| 5 | live apply 有代码级前提 | `entry.device_type ∈ CONSOLE_DEVICE_TYPES` 且平台 restorable,否则 409 `configuration_apply_unsupported`;qemu 还校验 netmiko 驱动与 entry device_type 一致 |
| 6 | 超时/结果落在哪一层 | 见 §3.4:排障看 node-status 层,判定受理看 job 层 |
| 7 | VPCS `ip` 命令与 `save` 竞速 | duplicate-address 检查 4–6 s,紧跟的 `save` 会存旧值;等 6 s 再 save(本阶段首次 DIFF 失败即此因) |
| 8 | 探针脚本自伤 | 非阻塞 socket 误加 `settimeout` 会让 drain 抛 `TimeoutError` 而非 `BlockingIOError`;VPCS 输出延迟需二次 drain(命令回显偶发滞后) |
| 9 | python urllib 直调 controller 401 | 同 token curl 200、urllib 401,未深究;轮询一律 curl+python 解析 |
| 10 | 无 selection 的节点跟随 `selected` set | 分配语义两分支:显式 selections(selection_revision 门)或默认跟随;前者响应的 `without_startup` 是"将交付"的预检信号 |

## 5. 结论与未覆盖

- **测试 1–4、7、8 通过;测试 5/6 环境性超时已定案外归因,零 PR 功能缺陷**。冒烟(阶段 41)+ 本阶段合计:**五引擎交付路径中四条全过**(IOU/Dynamips/VPCS/FRR=native,IOSv media+live apply console 回放),仅"boot 触发的 console 回放"在本机受 TCG 环境约束未跑通终态。
- 新增 PR 反馈点:回放 deadline 模型未独立 boot 等待余量(§3.1);修正一处既有反馈点表述:details 在 node-status 层存在、job 层缺(§3.4)。
- 未覆盖(本阶段范围外):IOSv startup replay 的读回校验(受 §3.1 环境约束)、其余 console 回放平台(NX-OS/ASA/XR/Junos…)、P1 清单(saved_state_kept media 路径实测、OFF+wipe 出厂启动、project export/import 往返、ZIP 边界、错误契约矩阵)、P2 清单(Dynamips console proxy 回归、串行化 409、RBAC 矩阵、并发 revision 冲突)。
- 现场留存:PC1 运行中(自存 `10.77.77.1/24`);CiscoIOSv-2 运行中(live apply 后 `SMOKE-IOSV`,running+startup 双落);Smoke-Set 含 IOSv-2 entry(可复用);文档 revision 18 / selection_revision 7。

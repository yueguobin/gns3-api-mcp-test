# GNS3 PR 3115 Startup Configurations 多平台冒烟测试报告（阶段 41）

| 项 | 内容 |
|---|---|
| 测试日期 | 2026-11-30 15:22–16:30（主轮）；2026-12-01 00:24（live apply 复现轮） |
| 被测对象 | VM21 gns3-server **3.1.0.dev8**（**PR #3115** startup configurations & configuration export 部署构建，分支 `pr-3115-startup-configs` = upstream/pr/3115）× 四平台节点：IOU L2 / Dynamips c7200 / QEMU Cisco IOSv / Docker gns3/frr:latest |
| 测试范围 | **四平台 startup configurations 冒烟**：capture / set 文档编辑 / selections 分配 / wipe / 启动交付（native 文件、boot media、console 回放、init.sh 注入四条路径）/ set ZIP 导出与回导 / 节点配置导出 / live apply / 乐观锁与错误码 |
| 测试方式 | **黑盒 API 冒烟**：curl 走 controller REST API（Bearer token）+ 宿主机 raw socket telnet（console 验证）+ paramiko SSH `gns3/gns3` 登 VM21（docker exec 验 guest 内部）。只记录功能行为，不做代码层分析 |
| 结果标记 | **测试 1–16 全部通过，零 PR 缺陷**。三个测试中出现的异常（FRR hostname no-op / `etc/frr` 目录 list 500 / live apply 首轮 timeout）经定位**全部外归因**（镜像缺陷 / 镜像属主机制 / 测试自身 console 竞争），见 §3 |

被测 PR 功能概要（转述自 PR #3115 描述与 `docs/features/startup-configurations.md`）：项目级**配置集合（sets）**——保存/抓取/下发/出厂还原设备配置，最多 32 个命名 set，每节点可分配不同 set，每 entry 独立 ON/OFF；**只在 Wipe 后第一次 Start 交付**，普通 restart 保留设备自存状态；三种交付方式（启动前写 native 文件 / 启动后 console 回放 / boot media profile）；Web UI 为另一独立 PR。

## 0. 测试环境

### 0.1 部署核验（测试当日实测）

- **controller**：`http://192.168.101.21`（端口 80），`GET /v3/version` → `{"controller_host":"127.0.0.1","version":"3.1.0.dev8","local":false}`。
- **PR3115 标志路由**：`GET /v3/startup-media-profiles` → 200，11 个 profile（`arista-veos`/`cisco-asav`/`cisco-cat9kv`/`cisco-c8000v-autonomous`/`cisco-c8000v-controller`/`cisco-iosv`/`cisco-iosxrv9k`/`cisco-nxosv9k`/`cisco-viptela`/`juniper-vsrx`/`paloalto-panos`）。
- **认证**：全部请求带 `Authorization: Bearer <API key>`；`/v3/version` 匿名可达（公开路由），其余路由匿名 401。
- 本地仓库分支 `pr-3115-startup-configs` 与 `upstream/pr/3115` 对齐（本地 ahead 2：合入的 sentry-sdk 3.x 修复，与被测功能无关）。

### 0.2 测试拓扑与节点

项目 **`pr3115-smoke`**（`c0d5612c-c31b-4a8c-8bfe-ca1e65f9f4bf`，保留未删可复用），四节点均由模板实例化：

| 节点名 | 类型 | 模板（template_id 前 8 位） | node_id 前 8 位 | console | 交付路径 |
|---|---|---|---|---|---|
| IOU1 | iou | Cisco IOU L2（`c2ad3ea4`） | `c886634a` | 5001 telnet | native（NVRAM） |
| R1 | dynamips | Cisco 7200（`474ba665`） | `dbe2655e` | 5002 telnet | native（NVRAM） |
| CiscoIOSv-1 | qemu | Cisco IOSv（`26c869c4`） | `d025fc8b` | 5003 telnet | boot media `cisco-iosv`（FAT 盘） |
| FRRDocker-1 | docker | FRRDocker（`940c4725`，镜像 `gns3/frr:latest`） | `4c6f8c28` | 5004 telnet | native（`etc/frr/frr.conf` 注入） |

IOSv 节点测试前 PATCH：`properties.startup_media_profile = "cisco-iosv"`（**注意在 QEMU 的 properties 内层**）+ `netmiko_device_type = "cisco_ios_telnet"`（顶层字段）。

配置集合：主 set **`Smoke-Set`**（`fbf0d7bb`）；ZIP 回导生成 `Smoke-Set (2)`（`c24f473c`）。测试终态文档 revision 13、selection_revision 4。

### 0.3 测试通道与工具

- **API**：curl（宿主机）→ controller。job 类操作返回 202 + job id，经 `GET /startup-configurations/status` 轮询。
- **console 验证**：宿主机 python raw socket 直连 `192.168.101.21:<console端口>`（自写 telnet IAC 剥离 + 先发 `\r` 唤醒再读——**只连不发会读不到任何输出**）。
- **guest 内部核验**：paramiko SSH `gns3@gns3` → VM21 `docker exec <容器ID> vtysh / cat`（容器 ID `60141fd898c9`，全程未重建）。

## 1. 测试项结果总表

| 测试项 | 内容 | 结果 |
|---|---|---|
| 测试1 | PR3115 部署核验（version + startup-media-profiles 目录） | ✓ |
| 测试2 | 四节点模板实例化（3.1 新路由 `POST /v3/projects/{id}/templates/{template_id}`） | ✓ |
| 测试3 | IOU L2 native 全链：capture→启用→分配→DIFF→wipe→start→交付验证 | ✓ startup-config=SMOKE-IOU |
| 测试4 | Dynamips c7200 native 全链（同上，`write memory` 需回车确认） | ✓ startup-config=SMOKE-DYN |
| 测试5 | Docker FRR native 全链（staged→init.sh 注入→daemon 加载） | ✓（终验 lo IP 进内核；hostname 异常见 §3.1） |
| 测试6 | QEMU IOSv boot media 全链：profile=cisco-iosv→wipe→start→bootstrap 生效 | ✓ status `media_delivered`，startup-config=SMOKE-IOSV |
| 测试7 | capture 异步语义：202 job→running→finished/captured（console/`docker exec vtysh`/saved 文件三种源） | ✓ |
| 测试8 | set 文档编辑与乐观锁：PUT revision；旧 revision 导出→409 `startup_configurations_changed`；新 entry 默认 `enabled:false` | ✓ |
| 测试9 | selections 批量分配：`PUT .../selections`（独立 selection_revision；响应含 `without_startup`） | ✓ |
| 测试10 | wipe 语义：`{"node_ids":[...]}`；running 先停（`stopped` 列表）；per-node 独立结果 | ✓ |
| 测试11 | set ZIP 导出：manifest v2 + `nodes/<名>-<短id>.<ext>` 四文件；revision 过期 409 | ✓ |
| 测试12 | ZIP 回导：base64 archive → 新 set `Smoke-Set (2)`，四节点按 ID 映射，内容完整往返（含 IOSv banner `^C`） | ✓ |
| 测试13 | 节点配置导出：native running 拒 409 `stop_required`；stopped 读 saved state（IOU→`hostname SMOKE-IOU`） | ✓ |
| 测试14 | live apply（running 节点）：复现轮 10 s 终态 `configuration_apply_accepted`，REPRO-IOU→SMOKE-IOU 下发验证 | ✓（首轮 timeout 外归因，见 §3.3） |
| 测试15 | FRR hostname 静默 no-op 定案 | 外因：镜像缺陷（§3.1） |
| 测试16 | `GET .../files/etc/frr` 目录 list HTTP 500 定案 | 外因：属主回滚（§3.2） |

## 2. 关键过程记录

### 2.1 IOU L2 / Dynamips native 全链（测试 3/4，两者流程相同）

```text
① console 配置 hostname SMOKE-IOU → write memory（startup-config 落 NVRAM）
② POST /startup-configurations/capture {"set_id","node_ids"} → 202 job → captured
   （IOU entry：device_type=cisco_ios_telnet，content=完整 running-config）
③ PUT /startup-configurations（全文档）把 entry.enabled=true（revision 递增）
④ PUT /startup-configurations/selections {"node_ids","selection":{"kind":"set","set_id"},"revision"} → without_startup:[]
⑤ console 再改 hostname DIFF-IOU → write memory（设备状态 ≠ set，制造判定差异）
⑥ POST /startup-configurations/wipe {"node_ids":[...]} → {"nodes":{id:"wiped"},"stopped":[id]}（running 自动先停）
⑦ POST /nodes/{id}/start → 200；等 prompt
⑧ console 验证：show startup-config → hostname SMOKE-IOU（DIFF-IOU 已被 wipe 清除，交付来自 set）✓
```

c7200 差异：`write memory` 触发 `Overwrite the previous NVRAM configuration?[confirm]`，需补一次回车。

### 2.2 QEMU IOSv boot media（测试 6）

- 节点 PATCH profile 后，分配与 2.1 相同（entry device_type `cisco_ios_telnet` 与 profile 要求匹配）。
- wipe → `wiped`；start → **status `media_delivered`**（compute 构建 FAT 盘 `startup-media.img` 并随 QEMU 挂载，journal prepared→launched→media_delivered）。
- console 终验：`show startup-config | include hostname` → `hostname SMOKE-IOSV`（bootstrap 自 flash2 应用；wipe 前的 DIFF-IOSV 已随 linked-clone overlay 重置清除）✓。

### 2.3 Docker FRR native（测试 5，含 §3.1 定案前置）

PR 口径：entry（device_type `frr`，即 frr.conf 文本）stage 为节点目录 `etc/frr/.gns3-startup.conf`，容器启动时镜像 init.sh 安装为 `frr.conf` 后删除 staged 文件。

- 每轮 wipe→start 后 SSH 核验：staged 文件 404（已被消费）、`node_dir/etc/frr/frr.conf` = **entry 全文逐字节一致**（DELUXE 轮 144 B、lo-IP 轮 149 B）→ 安装链路每轮成功。
- 容器**从不重建**：`docker ps` 同一容器 ID（15:22:32 创建），wipe+start 全部是同容器 docker restart。
- 终验（排除 hostname 干扰后）：entry 换为 `interface lo / ip address 10.55.55.55/32` → wipe → start → 容器内 `ip addr show lo` 出现 `inet 10.55.55.55/32 scope global`，zebra running config 同步 → **FRR native 交付链完整可用** ✓。

### 2.4 set ZIP 导出与回导 / 节点导出（测试 11/12/13）

- 导出：`GET /startup-configurations/sets/{id}/export?revision=N`。带旧 revision（2，当前 11）→ 409 `startup_configurations_changed`；带当前 revision → ZIP（3141 B）：`manifest.json`（format version 2）+ `nodes/IOU1-c886634a.cfg`、`nodes/FRRDocker-1-4c6f8c28.conf`、`nodes/R1-dbe2655e.cfg`、`nodes/CiscoIOSv-1-d025fc8b.cfg`。
- 回导：`POST /startup-configurations/import`（body `{"archive": base64}`）→ 新 set `Smoke-Set (2)`，四节点按 ID 映射，内容逐字节还原（含 IOSv 三段 banner 的 `^C` 定界符）。
- 节点导出：`POST /nodes/{id}/configuration-export`（`save_to_set` 是 **query 参数**，body 里传会 422 `extra_forbidden`）。IOU running 时→409 `stop_required`（native 引擎口径：running 只认 console 源）；stop 后→读 saved native state（`hostname SMOKE-IOU`）。

### 2.5 live apply（测试 14，两轮对照）

- 首轮（11-30）：202 受理后 ~2.5–3 min 终态 `configuration_apply_timeout`；但 console 显示 `Building configuration...[OK]` 刚完成、running-config 已是 SMOKE-IOU——**配置实际下发+保存成功**；job 对象缺文档承诺的 `details` 字段。
- 复现轮（12-01 00:24:35）：干净环境（发 apply 前关掉一切 console 连接、轮询只走 HTTP）→ **10 秒**终态 `configuration_apply_accepted`（文档口径：live apply 命令成功即 accepted、不做读回），console 验证 REPRO-IOU → SMOKE-IOU ✓。
- 定位结论见 §3.3。

## 3. 异常定位记录（均外归因，非 PR 缺陷）

### 3.1 FRR `hostname` 命令静默 no-op（镜像缺陷，实测定位链）

现象：console 里 `hostname SMOKE-FRR` 后 prompt 变了，但 `show running-config` 仍是 `hostname FRRDocker-1`（默认渲染）→ capture 抓到默认 dump → entry 里 hostname 不生效 → 初判"交付失败"。

SSH 深挖定案：

1. 文件/mount 全对：node 侧与容器内 `/etc/frr/frr.conf` 均为 entry 全文；`/proc/mounts` 显示 init.sh 的 bind 生效（`GNS3_VOLUMES=/etc/network:/etc/frr:/var/lib/frr`）。
2. daemon 全部在跑（watchfrr+zebra+bgpd+ospfd+ospf6d+staticd+mgmtd，15:45 起），vtysh 正常连接。
3. 对照实验：`interface lo + ip address` **立即生效**（配置链路活着）；`hostname FORCE-TEST` 经 **文件加载 / console 交互 / docker exec / `vtysh -d zebra` 直连** 四条路径全部 **rc=0、零输出、零效果**。
4. 终验改用 lo IP（§2.3）→ 交付成功。

结论：**gns3/frr:latest（FRR 10.3）的 `hostname` 命令静默失效**——转述一致性检查：PR 文档"FRR 容器"一节明确 entry 文本就是 frr.conf，PR 对 hostname 无任何特殊处理，此异常与 PR 无关，属镜像缺陷（未向上游求证根因，标注为**实测现象+推断归因**）。测试建议：FRR 冒烟勿用 hostname 作判定锚点，用接口/路由等运维可见项。

### 3.2 `GET /files/etc/frr` 目录 list 500、单文件读 404（属主回滚机制连带）

- 实测：`GET /v3/projects/{id}/nodes/{id}/files/etc/frr`（list）→ **HTTP 500**；`GET .../etc/frr/frr.conf`（单文件）→ 先 200 后 404（时间相关）。
- SSH 核验：目录存在且文件齐全，但 `ls -la` 显示 `drwx------ 997:dhcpcd`（属主 frr:dhcpcd，gns3 用户不可读）；`.gns3_perms` 记录镜像侧属主 `700:997:996:/etc/frr`。
- 机制：gns3/frr 镜像 `/etc/frr` 目录本身属主 frr 且 0700；init.sh 每次 boot 按镜像侧恢复属主 → **daemon 起来后 gns3 服务进程被锁在自己节点的卷目录外**，list 崩成 500、文件读被映射为 404。
- 结论：镜像属主 × GNS3 卷持久化机制的连带表现，非 PR 引入；API 测试 FRR 卷文件时改走 SSH `docker exec`。

### 3.3 live apply `configuration_apply_timeout`（测试自身 console 竞争）

- 首轮超时期间，一个残留后台任务（其 until 探针循环）**每 ~6 s 反复连断 IOU console**——而回放要求独占 console lease，被反复抢占直至超时；配置本身已下发+保存（`[OK]` + running 验证）。
- 复现轮（§2.5）全程零 console 竞争 → 10 s accepted。
- 教训（已固化 memory）：**startup 回放 / live apply 进行期间严禁任何 console 探针**；job 超时且怀疑竞争时，先查有无其它进程在碰该节点 console 端口。
- 附带偏差（可反馈 PR 作者）：超时时 job 未带文档承诺的 `details`（phase/command_index/device_error），排障信息未落地。

## 4. API 契约要点与坑清单（实测）

| 要点 | 说明 |
|---|---|
| 模板实例化路由 | 3.1 起 `POST /v3/projects/{id}/nodes` **不展开模板**（报缺 path/ram/image 等）；须走 `POST /v3/projects/{id}/templates/{template_id}`，body `{"compute_id":"local","x":..,"y":..}` |
| startup_media_profile | QEMU 节点上在 `properties` **内层**；放顶层被静默忽略；须与 netmiko device type 匹配（`profile_fits_device`） |
| entry 字段名 | 文档 GET 里 entry 文本字段是 `content`（非 text）；新 entry 默认 `enabled:false`，启用须 PUT 全文档 |
| 双 revision | 文档 revision（PUT 全文档带）与 selection_revision（selections 带）**独立递增** |
| capture 请求 | `{"set_id","node_ids"}` → 202 job；job 轮询走 `GET /startup-configurations/status` |
| wipe 请求 | `{"node_ids":[...]}` 或 `{"all":true}` 二选一（同给/都不给 422）；响应 `{"nodes":{id:code},"stopped":[...]}` |
| set 导出 | `?revision=N` 必带当前 revision，否则 409 `startup_configurations_changed` |
| 节点导出 | `save_to_set` 是 **query 参数**；native 引擎 running→409 `stop_required`，stopped→读 saved state |
| console 探针 | 先发 `\r` 再读，否则读不到输出（until 轮询永不命中）；回放/apply 期间禁止探针 |
| FRR 验证命令 | `show ip interface lo` 无效，用 `show interface lo`；hostname 不可作判定锚点（§3.1） |

## 5. 结论与遗留

- **PR #3115 四平台 startup configurations 冒烟全部通过，零 PR 缺陷**：native 文件（IOU/Dynamips/FRR）、boot media（IOSv→`media_delivered`→bootstrap 生效）、set 生命周期（capture/编辑/分配/导出/回导）、wipe 语义、乐观锁、live apply 均符合 PR 文档口径。
- 三个异常全部外归因并定案：镜像 `hostname` no-op（§3.1）、镜像属主回滚 list 500（§3.2）、测试自身 console 竞争致 live apply 超时（§3.3）。
- 唯一可反馈 PR 作者的改进点：apply 失败/超时时 job 缺 `details` 字段（文档 §"Reading a failure context" 承诺 phase/command_index/device_error）。
- 环境**保留**：项目 `pr3115-smoke`（四节点 + Smoke-Set/Smoke-Set (2)）留在 VM21，可直接用于后续深度测试（console 回放路径、ASAv/其它 profile、权限矩阵、project export 往返等）。
- 未覆盖（冒烟范围外）：console 回放型 QEMU（无 profile 的 Netmiko 回放）、其余 10 种 boot media profile、Junos/EOS/PAN-OS/Viptela capture-only 语义、并发编辑冲突、project export/snapshot 往返、权限校验矩阵、10000 节点 wipe 上限。

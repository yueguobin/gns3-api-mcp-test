# docker 参数机制 e 轮报告：Chromium / Ostinato Wireshark / Mikrotik WinBox / MikroTik WinBox 2026（12-15）

- 项目 `docker-params-e` = dc5feb22-a10d-4846-b682-2678a1a8d625（本轮收尾节点 4/4 已删，项目保留空壳）
- 全程 MCP 接口（node_* / node_console_exec / node_file_*），零 docker CLI
- 节点：Chromium-1(76c28544, vnc:5902)、OstinatoWireshark-1(e78607b7, vnc:5903)、MikrotikWinBox-1(e5d71955, vnc:5904)、MikroTikWinBox2026-1(d7937b54, vnc:5905)
- 模板原始参数四项全 null/[]（start_command/environment/extra_hosts=null，extra_volumes=[]），node_get 记录在案
- 4 模板 console_type **全=vnc 像素流**（重型图形镜像：Xvfb/浏览器/wine，console 非交互 shell）

## 结果总表（每模板 12 项，4 模板判定逐一相同）

| 测试 | Chromium | Ostinato | WinBox | WinBox2026 |
|---|---|---|---|---|
| 1 裸参数创建+启动 | PASS | PASS | PASS | PASS |
| 2 start_command 覆盖(sleep 3600)/恢复 | PASS① | PASS① | PASS① | PASS① |
| 3 environment 三变量(LAB_VAR/LAB_NUM/LAB_PATH2) | PASS② | PASS② | PASS② | PASS② |
| 4 extra_hosts（本轮单条：v4×2+v6×2） | PASS(v4) | PASS(v6) | PASS(v4) | PASS(v6) |
| 5 extra_volumes /labvol 持久 | PASS | PASS | PASS | PASS |
| 6 负对照 /tmp/ephemeral.txt 写入确认 | PASS | PASS | PASS | PASS |
| 7 extra files（root + sub/dir/note.txt） | PASS | PASS | PASS | PASS |
| 8 生命周期 stop→start×2 全参数复查 | PASS | PASS | PASS | PASS |
| 9 关项目前状态记录 | started | started | started | started |
| 10 重开全 stopped + 四参数持久 | PASS | PASS | PASS | PASS |
| 11 重开后再验证 | PASS③ | PASS③ | PASS③ | PASS③ |
| 12 node_stop_all + 4/4 删除 | PASS | PASS | PASS | PASS |

**48 PASS + 0 FAIL（全降级口径，判定依据见注）。**

注：
- ① **vnc 像素流无文本通道**：console_exec 拒接（"no text command channel" 4/4 实测）→ echo/cat/sh -c 组合取证全部不可用；观察通道=节点目录文件 API（vnc.log / ubridge.log / 应用产物 / bind 源文件）+ node_get properties。start_command 覆盖对 4 个 GUI 镜像**无效但无毒**：API 接受+容器重建+持久，但 vnc.log 重现新时间戳（23:25:2x vs 首轮 23:23:2x）证明 Xvnc 图形栈照常启动=**ENTRYPOINT 固定 CMD 被忽略**。与 a 轮 endhost（覆盖=替换 CMD 唯一保活）、c 轮 OpenLDAP/b 轮 PyATS（覆盖秒退不可存活）三态并列。恢复 `""`（规范化回 null）即回原态。
- ② environment 逗号串 API 层接受+持久+触发重建，但设备侧三变量形态未取证（vnc 无 shell，envdump-sh 探针前提=覆盖有效，①已证无效）；a/d 轮已证设备侧正确分隔符=换行（逗号会并成单变量）——**勿把"接受"当"正确"**。
- ③ /tmp 负对照在 vnc 窗口**不可构造**：file API 写的是宿主 node_dir（server 侧 project-files/docker/<node_id>/），vnc 无 shell 无法往容器内 /tmp 放探针 → ephemeral.txt 跨 close/reopen 必然存活（宿主持久）。该"存活"是 API 语义的必然，不构成对容器生命周期的反证；a/d 轮负对照成立的前提是有 shell 能测容器内 /tmp（语义同 a 轮⑤：file API 容器可见仅限 bind 目录）。

## 机制定案（全部实测，除注明推断）

1. **extra_hosts 多 host 组合全形态被拒**（本轮最大发现）：v4+v6 逗号、v4+v4 逗号、空格分隔、分号分隔、JSON 数组——6 形态 4 模板全报 "Error executing tool" 无细节；与 a/d 轮结论互证：**多 host 只有换行分隔一条路**（a 轮换行 v4+v6 双条全过+/etc/hosts 落位）。单条 `host:ip` 中 IPv6 多冒号不碍事（v6 单条接受+重建正常）。本轮每节点单条完成测试：v4（labhost4a:192.0.2.45）×2 + v6（labhost6a:2001:db8::45）×2。
2. **vnc.log 判读规律（本轮新定案）**：仅在**容器重建**时重写（改参/close-reopen 后启动时间戳刷新 23:23→23:25→23:29→23:33）；**纯 stop/start 不刷新**（mtime/content 停留在上一次重建）。判「重建发生」用它；判「栈活着」用 ubridge.log（每次 start 都刷新）+ 应用产物（Chromium profile `Local State`/`Default/` mtime 持续推进，纯重启后 23:30:55–23:32:09 实证 Chromium 真重启）。
3. **容器生命周期三分在 GUI 栈复现**（container_id 铁证，与 a/b 轮一致）：stopped 态 node_update 改 docker 参数=立即重建容器；纯 stop/start=同容器复用（id 不变，.gns3_perms 被重写为 17KB 权限清单）；project close→reopen=容器清理重建（id 再变，stopped 态）→ node_start 图形栈复活（vnc.log 重建刷新 23:33:05 4/4 + ubridge.log 23:33:3x 4/4）。
4. **项目级参数重建链路完整闭合**：close 前 started → reopen 全 stopped（不自启）+ 四参数全持久 → start 全成功。
5. extra_volumes：`["/labvol"]` 接受+重建；bind 源=node_dir/labvol，file API 写入即落 bind（a/b 轮同款）；容器侧可见性系推断（机制同 XRd/SRL 轮整树 bind，本窗口无法容器内复核）。
6. 本批（init 正常跑的非 skip_init 容器）节点目录**无 /etc/hosts bind 源文件**——extra_hosts 走 docker HostConfig.ExtraHosts 原生注入（推断）；XRd/SRL 轮的"server 代写 hosts bind"机制仅针对 skip_init 容器（3daebe8 定案），两机制并存不矛盾。
7. 4 模板零差异：同为 gns3 GUI docker 栈（Xvnc TigerVNC 1.16.1，同构 1395 字节 vnc.log），测试 1–12 行为逐一相同。

## 意外发现

- vnc.log 刷新与容器重建强绑定（定案 2）——用 vnc.log 时间戳判"覆盖生效/图形栈死亡"会假阴性（测试2 首判据即踩此坑，靠内容时间戳+Chromium profile 双证据纠偏）。
- .gns3_perms 纯重启时被重写为 17KB 逐文件权限清单（首轮 32B → 重启后 17248B，Chromium profile 树全量记录），可作"容器经历过 stop/start"旁证。

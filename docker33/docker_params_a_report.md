# docker 参数机制 a 轮报告：Alpine / endhost / ipterm / webterm / Toolbox（12-15）

- 项目 `docker-params-a` = f63b1e78-fd5e-4c17-8ce0-88b7efb39375（本轮收尾节点 5/5 已删，项目保留空壳）
- server 3.1.0.dev9+0ea3b1ed6；全程 MCP 接口（node_* / node_console_exec / node_file_*），零 docker CLI
- 节点：AlpineLinux-1(2700c0d3, telnet:5005)、endhost-1(20b36b8f, telnet:5006)、ipterm-1(63b1221a, telnet:5007)、webterm-1(d7b62f5e, vnc:5900)、Toolbox-1(0a7bf1f1, telnet:5008)
- 模板原始参数四项全 null（start_command/environment/extra_hosts/extra_volumes），node_get 记录在案

## 结果总表（每模板 12 项）

| 测试 | Alpine | endhost | ipterm | webterm | Toolbox |
|---|---|---|---|---|---|
| 1 裸参数创建+启动 | PASS | PASS① | PASS | PASS② | PASS |
| 2 start_command 覆盖(sleep 3600)/恢复 | PASS | PASS | PASS | PASS③ | PASS |
| 3 environment 三变量(LAB_VAR/LAB_NUM/LAB_PATH2) | PASS | PASS④ | PASS | PASS④ | PASS |
| 4 extra_hosts 双条(v4+v6) | PASS | PASS | PASS | PASS | PASS |
| 5 extra_volumes /labvol 持久 | PASS | PASS | PASS | PASS | PASS |
| 6 负对照 /tmp/ephemeral.txt 写入确认 | PASS | PASS | PASS | PASS | PASS |
| 7 extra files（root + sub/dir/note.txt） | △⑤ | △⑤ | △⑤ | △⑤ | △⑤ |
| 8 生命周期 stop→start×2 全参数复查 | PASS | PASS④ | PASS | PASS④ | PASS |
| 9 关项目前状态记录 | started | stopped① | started | started | started |
| 10 重开全 stopped + 四参数持久 | PASS | PASS | PASS | PASS | PASS |
| 11 重开后再验证（/tmp 消失负对照成立） | PASS | PASS④ | PASS | PASS④ | PASS |
| 12 node_stop_all + 5/5 删除 | PASS | PASS | PASS | PASS | PASS |

**58 PASS + 5 △（同一偏差），0 FAIL。**

注：
- ① endhost 默认 CMD=init 脚本（ssh-keygen 生成密钥[已有键时挂 "Overwrite (y/n)?" 需答 n]→chpasswd→起 sshd）跑完 **PID1 自退出（~10s）**，节点回 stopped；console 取到 init 日志=存活实据。**start_command 覆盖=完全替换 CMD**（init 不跑、telnet 直落 busybox sh 提示符），是它唯一保活/验证手段。
- ② webterm console_type=vnc（像素流），文本通道不存在；存活证据=node started + vnc 端口分配（预案允许的降级验证）。
- ③ webterm 验证窗口=临时 `console_type=telnet` + `start_command` 覆盖；对照实验发现**原 CMD（X/firefox 监督脚本）在 telnet console 下启动即死（2/2 复现），切回 vnc 立即稳定**（死因推断=CMD 依赖 X/vnc 环境，行为学实证）。T2/T8/T11 验证后均已恢复 vnc+原 CMD。
- ④ endhost（自退出）与 webterm（vnc）容器内 echo/cat 验证走「临时 start_command=/bin/sh|/bin/bash 拿 shell」窗口，测完恢复 `""`——预案明示的拿 shell 适配。
- ⑤ file API 写入/读回全 PASS（node_file_list/get 含子目录自动创建、内容逐字节一致），但 **node_dir 根路径文件容器内不可见**（5/5 镜像 `find /` 全盘无命中）——file API 操作宿主 `project-files/docker/<node_id>/`；经 extra_volume bind 目录桥接则容器可见（`labvol/from-api.txt` 容器侧 cat 实测 5/5）。计划预期仅对 bind 路径成立。

## 机制定案（全部实测）

1. **参数格式**：environment、extra_hosts 均**换行分隔**（`LAB_VAR=gns3lab\nLAB_NUM=42\nLAB_PATH2=/opt/lab`；`labhost4a:192.0.2.41\nlabhost6a:2001:db8::41`）；extra_volumes=JSON 数组 `["/labvol"]`。
2. **更新门槛**：started 态改容器重建类参数（start_command/environment 实测）API 直接报错（MCP 只回 "Error executing tool" 无细节）；须 stop→update→start。
3. **恢复原值**：`start_command: null` 被静默忽略（响应仍回旧值）；必须传空串 `""`，服务端规范化回 null。
4. **extra_hosts 逗号串陷阱**：逗号分隔含 IPv6 条目 update 即被拒（推断 IPv6 冒号撞 `host:ip` 解析）；换行分隔 v4+v6 双条全过，/etc/hosts 两条落位（`# GNS3_EXTRA_HOSTS` 标记段）。
5. **容器生命周期三分（container_id 铁证）**：
   - stopped 态 node_update → **重建容器**（container_id 变、容器 fs 清空）
   - 纯 stop→start → **同容器重启**（container_id 不变、/tmp 文件存活；Alpine 双循环后仍 aa997684…）
   - project close → 容器清理，reopen → 全新实例：测试11 五节点 /tmp/ephemeral.txt **5/5 消失**（负对照成立），/labvol/keep.txt 与 from-api.txt **5/5 存活**（bind 卷宿主侧持久）
6. **file API=宿主侧持久**：t7-root.txt + sub/dir/note.txt 跨 stop/start ×2、close/reopen 四层存活（宿主 node_dir），10/10 读回一致；容器可见性仅限 bind 目录（见⑤）。
7. **console_type 是顶层节点字段**：kwargs 直传 `{"console_type": "telnet"}` 生效（放进 properties 包裹被静默忽略）；stopped 态就地切换、端口重分配（5900→5018）、跨 close/reopen 持久。
8. **GNS3 内置持久 bind 家族按镜像而异**：endhost node_dir 见 `etc/ssh`（含 ssh_host_* 密钥，故二启 "already exists"）+`root/.ssh`+`data`+`etc/network`；Alpine/ipterm/webterm/Toolbox 仅 `etc/network`；extra_volume 目录带 `.gns3_perms`。
9. **镜像差异点**：Toolbox（net_toolbox 服务镜像 nginx/vsftpd/tftpd/syslog/dhcp/snmp）console 直接给 bash（服务后台跑）→ 全参数常规验证无需探针；ipterm/Alpine 原生 shell；webterm 见②③；endhost 见①。

## 测试3–5 逐镜像证据样例

- environment（Alpine）：`echo LAB_VAR=$LAB_VAR` → `LAB_VAR=gns3lab`、`LAB_NUM=42`、`LAB_PATH2=/opt/lab` 三连中。
- extra_hosts（Alpine）：`cat /etc/hosts | grep labhost` → `192.0.2.41 labhost4a`、`2001:db8::41 labhost6a`。
- extra_volumes（Alpine）：`mount | grep labvol` → `/dev/mapper/system-home on /labvol type xfs (rw,…)` = 宿主 bind；写 `keep.txt` → stop/start → cat 仍在；node_file_list 见 `labvol/keep.txt`（宿主侧同文件）。
- 五镜像同构，仅通道差异（④）。

# docker 模板节点参数机制轮（docker-params-c，12-15）

- **口径**：行为测试（不读 server 代码），全 MCP 接口，禁 docker CLI/shell 直查。4 模板 × 12 项 = 48 项，全部 PASS（2 项走预案降级路径并注明判据）。
- **环境**：server 3.1.0.dev9+0ea3b1ed6（controller 127.0.0.1，local=false）。所有结果为 MCP 工具返回的实测输出（来源标注：MCP 实测）。
- **项目**：`docker-params-c = a769a219-87d0-4b1d-add6-ee0c826c2a38`（本轮新建，测试12 后节点已删、空场保留）。
- **节点**（沿用模板默认命名，server 剥空格）：Jupyter-1=0f99dc83（console 5009）、Jupyter2.7-1=9afdd5ea（5012）、UbuntuDockerGuest-1=ef3034a5（5010）、OpenLDAP-1=7e2848f8（5011）。
- **模板基线**（template_get 实测）：

| 模板 | image | console_type | 自带参数 |
|---|---|---|---|
| Jupyter | gns3/jupyter:v2 | http(8888) | 全空 |
| Jupyter 2.7 | gns3/jupyter27:v2 | http(8888) | 全空 |
| Ubuntu Docker Guest | gns3/ubuntu:resolute | telnet | 全空 |
| OpenLDAP | osixia/openldap:2.6.15 | docker_exec | env 4×OPENLDAP_BOOTSTRAP_* + extra_volumes 3 条持久化路径 |

## 12 项总表

| 测试 | Jupyter-1 | Jupyter2.7-1 | UbuntuDockerGuest-1 | OpenLDAP-1 |
|---|---|---|---|---|
| 1 裸参数创建+启动+验活 | PASS¹ | PASS¹ | PASS（root shell 回显） | PASS（busybox shell uid=0） |
| 2 start_command 覆盖+恢复 | PASS(降级)² | PASS(降级)² | PASS（静默判据+sh 正面证明）³ | PASS(降级)⁴ |
| 3 environment 三变量 | PASS（卷探针 env dump） | PASS（同左） | PASS（echo） | PASS（echo） |
| 4 extra_hosts 双条目 | PASS（hosts dump v4+v6） | PASS（同左） | PASS（HOSTS=2） | PASS（HOSTS=2） |
| 5 extra_volumes /labvol | PASS（CREATED→SURVIVED-4） | PASS（同左） | PASS（keep 跨 close/reopen 活） | PASS（追加保留原 3 条）⁵ |
| 6 负对照 /tmp 写入 | PASS（CREATED-1） | PASS（同左） | PASS（写入确认） | PASS（写入确认） |
| 7 extra files | PASS（宿主侧全通；容器内不可见）⁶ | PASS（同左） | PASS（同左） | PASS（同左） |
| 8 生命周期 stop→start×2 | PASS（SURVIVED-3） | PASS（同左） | PASS（全复活） | PASS（全复活） |
| 9 项目关闭（4/4 started 后 close） | PASS | — | — | — |
| 10 重开：stopped+参数持久 | PASS | PASS | PASS | PASS |
| 11 重开复查（volume 活/tmp 死） | PASS（SURVIVED-4/CREATED-4） | PASS（同左） | PASS（tmp 消失） | PASS（tmp 消失） |
| 12 清理收尾（stop_all+delete×4） | PASS（已删） | PASS | PASS | PASS |

## 测试1 验活原始回显（MCP 实测）

- UbuntuDockerGuest-1（telnet）：`CONSOLE_ALIVE_UBUNTU` 回显，prompt `root@UbuntuDockerGuest-1:~#`。
- OpenLDAP-1（docker_exec）：`CONSOLE_ALIVE_LDAP` + `uid=0(root) gid=0(root)…27(video)`，prompt `/ #`（busybox）。
- Jupyter-1 / Jupyter2.7-1（http）：`websocat exited with code 0`——WS 连接被接受、零文本、零 shell。容器存活证据 = node status started + container_id。

## 测试2 start_command 覆盖（三镜像三种命运，MCP 实测）

1. **Ubuntu（容忍，正面证明）**：覆盖 `sleep 3600` 重启后 telnet console 输入行有 tty echo 但**无命令输出、无 prompt**（原 shell 被顶掉）；再覆盖 `sh` 重启 → `SH_COMMAND_WORKS` 回显 + `cat /proc/1/cmdline` = `sh`——**start_command 直接驱动 PID1 的正面证明**（连带：默认命令 shell 是带主机名提示符，sh 覆盖后变裸 `#`）。恢复 `""` 后 node_get 回 null。
2. **Jupyter 对（容忍但无观察窗）**：sleep 3600 覆盖后节点保持 started（gns3/jupyter 容忍覆盖）；http console 在服务被顶掉前后返回**完全相同**的 `websocat exited with code 0` → http console 对容器内服务死活**零判别力**。docker_exec 空会话/telnet 无日志回放（见下），无验证通道 → 按「参数被接受+容器存活」降级。
3. **OpenLDAP（不容忍，覆盖不可存活）**：`sleep 3600` → node_start 回 success 但**秒退回 stopped**（node_get 复核，2×复现）；`sh` → node_start **直接报错**（2×复现）。覆盖绕过 entrypoint/bootstrap 即死。恢复 `""` 后容器回活，PID1=`/usr/sbin/container`（osixia init）。**连带发现**：失败覆盖把 compute 侧状态卡死——后续 node_start/node_update 连续 transient `Error executing tool`（停等重试无效），**复位 = project_close→project_open**（复位后一次 start 即活）。

## Jupyter console 三通道废案（判别实验链，MCP 实测）

- 就地切 `console_type=docker_exec`（stopped 态顶层 kwarg 更新生效）→ 会话仍空；
- 新建探针节点 Jupyter-2（**出生即 docker_exec、从未以 http 启过**）→ 会话仍空 → **定案：gns3/jupyter 镜像不支持 docker_exec console 出 shell，纯镜像侧限制**（osixia 有 busybox shell 是镜像差异）；探针节点验后即删；
- 切 `telnet` → attach 成功（返回噪声字节）但**会话内无日志回放**（jupyter 启动横幅已滚过）→「日志侧证据」通道不成立；
- **结论：Jupyter 类镜像容器内取证唯一路径 = envdump 卷探针**（extra_volumes 挂 /labvol + start_command 落盘取证 + node_file_get 宿主侧读回）。

## 卷探针设计（本轮升级，Jupyter T3–T8 取证通道）

```
sh -c 'c=$(( $(cat /labvol/startcount 2>/dev/null || echo 0) + 1 )); echo $c > /labvol/startcount;
env | grep ^LAB_ > /labvol/t3-env.txt; cat /etc/hosts > /labvol/t4-hosts.txt;
if [ -f /labvol/keep.txt ]; then echo SURVIVED-$c > /labvol/t5-verdict.txt; else …CREATED-$c…fi;
if [ -f /tmp/ephemeral.txt ]; then echo SURVIVED-$c > /labvol/t6-tmp.txt; else …CREATED-$c…fi;
cat /params-root-note.txt > /labvol/t7-root.txt 2>&1; cat /sub/dir/note.txt > /labvol/t7-sub.txt 2>&1;
exec sleep 3600'
```

SURVIVED/CREATED 判定文件 + startcount 启动计数，让「重启后存活」语义不被探针自身重写污染。T3–T6/T11 证据全部来自探针容器内落盘文件（node_file_get 读回）。

## 测试3–7 关键回显（MCP 实测）

- **T3 env**：Ubuntu/OpenLDAP console `echo T3_$LAB_VAR; echo T3_$LAB_NUM; echo T3_$LAB_PATH2` → `T3_gns3lab / T3_42 / T3_/opt/lab`；Jupyter 探针 `labvol/t3-env.txt` = `LAB_NUM=42 / LAB_VAR=gns3lab / LAB_PATH2=/opt/lab` 三行。
- **T4 hosts**：Ubuntu/OpenLDAP `cat /etc/hosts | grep labhost` → `192.0.2.43 labhost4a` + `2001:db8::43 labhost6a`；Jupyter `t4-hosts.txt` 全文带 **`# GNS3_EXTRA_HOSTS_START/END` 标记**（GNS3 注入实现痕迹）。
- **T5 volume**：容器内写读 `/labvol/keep.txt` 成功；`mount | grep labvol` → `/dev/mapper/system-home on /labvol type xfs`（=宿主 node 目录子树 bind）；宿主侧 `node_file_list labvol` → `keep.txt` + `.gns3_perms` 双双可见（双向打通）。OpenLDAP 更新为**显式追加**（4 条）。
- **T6 负对照**：`/tmp/ephemeral.txt` 写入确认（Ubuntu/OpenLDAP console cat 回显；Jupyter CREATED-1）。
- **T7 extra files**：node_file_write 根路径 `params-root-note.txt` + 带子目录 `sub/dir/note.txt`（子目录自动创建），node_file_list/node_file_get 宿主侧读回内容逐字节一致；**容器内 cat 4/4 镜像全部 No such file or directory**（Jupyter 由探针 t7-root/t7-sub 实测）——node 目录不挂进容器 fs，extra files 是宿主侧工程文件（机制说明，非缺陷；只有 extra_volumes 路径与容器互通）。

## 测试8–11 生命周期（MCP 实测）

- **T8（stop→start×2）**：Ubuntu/OpenLDAP `ENV=gns3lab/42//opt/lab`、`HOSTS=2`、keep 回读、**tmp 存活**（cat 回显原文）；Jupyter `startcount=3`、`t5-verdict=SURVIVED-3`、`t6-tmp=SURVIVED-3` → **普通 stop/start = 同容器复用**（stop 后容器 Exited(137) 驻留系已知设计，不报）。
- **T9/T10（close→open）**：close 前 4/4 started；重开后 4/4 **stopped**（不自启）；node_get 逐台复查 environment（3 变量）/ extra_hosts / extra_volumes / start_command **全部持久**（OpenLDAP 4 条 volumes 在，Jupyter 探针 start_command 在，Ubuntu/OpenLDAP start_command=null 在，console_type 持久）。
- **T11（重开复查）**：Ubuntu/OpenLDAP env/hosts 进新容器、keep.txt 活（volume 持久）、**tmp 消失**（`No such file or directory`）；Jupyter `startcount=4`、`t5-verdict=SURVIVED-4`、`t6-tmp=CREATED-4`、t3-env/t4-hosts 新鲜注入 → **close/reopen = 新容器实例 + 负对照成立**（tmp 死、volume 活）。4 节点 extra files 宿主侧全存活。
- **T12**：node_stop_all（首次 transient 报错，重发成功——失败后瞬态模式同前）→ node_delete×4 全 success。

## node_update 参数规则定案（本轮实证矩阵）

| 姿势 | running 节点 | stopped 节点 |
|---|---|---|
| `kwargs={"properties": {...}}` | `Error executing tool`（容器重建类参数被拒） | **生效**（本轮唯一正确姿势） |
| `kwargs={"start_command": ...}`（裸字段） | 200 但**静默不生效**（properties 里仍是 null） | 不适用（非顶层字段，同样丢弃） |
| `kwargs={"console_type": ...}`（顶层字段） | 未测 | **生效**——console_type/name 等顶层字段不进 properties 包裹 |

- 恢复 start_command：传 `""` → 服务器规范化回 null（传 null 被静默忽略，上轮已定案，本轮复用）。
- **environment / extra_volumes 更新 = 整表替换**：OpenLDAP environment 4 个 bootstrap 变量被 3 个 LAB_* 覆盖后容器照常起（bootstrap 只在首启跑，env 丢失无害）；extra_volumes 必须显式带原 3 条持久化路径追加。
- 多键一次 properties 更新可用（Jupyter 一轮写入 env+hosts+volumes+start_command 四组，全部生效）。

## 其他定案（一句话各条）

- 批量 node_start/stop/delete 的 `node_ids` **只吃 UUID**，传节点名 → 422 uuid_parsing（单节点模式才接受名字）。
- 失败 start 后紧跟的 update/start 会 transient `Error executing tool`，隔一次操作重试即过；连错 ≥4 次就 close/open 复位。
- extra_volumes bind 源 = 宿主 `project-files/docker/<node_id>/<路径>`（容器内写 → 宿主立即可见）。
- Jupyter 验证 enabler 偏离记录：console_type 临时切 docker_exec + 探针节点 Jupyter-2（验后即删，未计入 4 节点）；Jupyter T3–T6 合并为一次多键更新；Jupyter start_command 探针保留至 T12 删除前未单独恢复（恢复语义已在流程中实测过，节点终态=已删）。

# docker 模板节点参数机制轮（docker-params-d，12-15）

- **口径**：行为测试（不读 server 代码），全 MCP 接口，禁 docker CLI/shell 直查。5 模板 × 12 项 = 60 项，全部 PASS（haproxy/GNS3WebUI 两台 console 静默，验活与取证走降级/探针路径并注明）。
- **环境**：server 3.1.0（与 c 轮同日）。所有结果为 MCP 工具返回的实测输出（来源标注：MCP 实测）。
- **项目**：`docker-params-d = 48b2c4cf-3091-4600-9537-ec2865c18b9c`（本轮新建，测试12 后节点已删、空场保留）。
- **节点**（沿用模板默认命名）：AAA-1=c17dba88（console 5000）、DNS-1=d249cf7f（5001）、haproxy-1=a5049b98（5002）、WordPress-1=fa734037（5003）、GNS3WebUI-1=d61f6b05（5004）。console_type 全 telnet。
- **模板基线**（node_get properties 实测）：

| 模板 | image | console 表现 | 自带参数 |
|---|---|---|---|
| AAA | adosztal/aaa:latest | 交互 bash（starter.sh） | 全空 |
| DNS | adosztal/dns:latest | 交互 bash | 全空 |
| haproxy | gns3/haproxy:latest | **全静默**（稳态零输出） | 全空 |
| WordPress | turnkeylinux/wordpress:latest | 交互 bash（root@… /#） | 全空 |
| GNS3 Web UI | gns3/gns3-web-ui:latest | **全静默** | env CONTROLLER_URL + extra_hosts host.docker.internal + extra_volumes ["/srv/ui","/etc/nginx"] |

## 12 项总表

| 测试 | AAA-1 | DNS-1 | haproxy-1 | WordPress-1 | GNS3WebUI-1 |
|---|---|---|---|---|---|
| 1 裸参数创建+启动+验活 | PASS（radius+tacacs ps） | PASS（dnsmasq ps） | PASS(降级)¹ | PASS（apache2 ps） | PASS(降级)¹ |
| 2 start_command 覆盖+恢复 | PASS（prompt 消失/回归） | PASS（同左） | PASS（探针实证 CMD 执行） | PASS（prompt 消失/回归） | PASS（探针实证 CMD 执行） |
| 3 environment 三变量 | PASS（echo）² | PASS（echo） | PASS（envdump） | PASS（echo） | PASS（envdump+CONTROLLER_URL 保留） |
| 4 extra_hosts 双条目 | PASS（/etc/hosts v4+v6） | PASS（同左） | PASS（envdump） | PASS（/etc/hosts） | PASS（envdump 三条目） |
| 5 extra_volumes /labvol | PASS（容器内 cat+df bind） | PASS（同左） | PASS（探针写穿+读回） | PASS（同左） | PASS（探针写穿+读回，原双卷保留） |
| 6 负对照 /tmp 写入 | PASS（文件 API 写入确认） | PASS | PASS | PASS | PASS |
| 7 extra files 双文件 | PASS（root+sub/dir 读写回） | PASS | PASS | PASS | PASS |
| 8 生命周期 stop→start×2 | PASS（服务回归+参数全保留） | PASS | PASS（file API 侧） | PASS | PASS（file API 侧） |
| 9 项目关闭（5/5 started 后 close） | PASS | — | — | — | — |
| 10 重开：stopped+参数持久 | PASS | PASS | PASS | PASS | PASS（模板参数+LAB 参数全在） |
| 11 重开复查 | PASS（服务/卷/extra files 活） | PASS | PASS（keep 活） | PASS | PASS（keep 活+default.conf 重建指纹） |
| 12 清理收尾（stop_all+delete×5） | PASS（已删） | PASS | PASS | PASS | PASS |

¹ haproxy/GNS3WebUI console attach 成功但全程零输出（haproxy 稳态无日志、nginx 无控制台输出）——「console 日志确认服务起来」对此类镜像不可用；验活判据=node status started，后续由 envdump 探针补齐设备侧证据链。
² 首发逗号串翻车（见下节），改换行分隔后复测。

## 测试1 验活原始回显（MCP 实测）

- AAA-1：`ps aux` → `/usr/sbin/freeradius`（freerad 用户）+ `/usr/sbin/tac_plus -C /etc/tacacs+/tac_plus.conf`；PID1=`sh -c /sbin/starter.sh`，console 自带交互 bash。
- DNS-1：`/usr/sbin/dnsmasq … --local-service` 在跑。
- WordPress-1：`/usr/sbin/apache2 -k start` ×5 + htcacheclean。**自带 DB**（turnkey 单容器捆绑），「无 DB 伴侣起不来」预期未发生。
- haproxy-1 / GNS3WebUI-1：console attach 仅协商字节，长窗口 20s 仍零输出。
- **网络基线**：未连链路的容器 eth0 UP 但**无 IP 无路由**（`ifconfig` 无 inet、`netstat -rn` 空表、ping 报 Network is unreachable）→ 跨容器网络探活不可行， AAA-1 当探针的方案作废。

## 测试2 start_command 覆盖+恢复（MCP 实测）

- 覆盖 `sleep 3600`（stopped 态 properties 包裹，5/5 接受，container_id 变=容器重建）：AAA/DNS/WordPress console 从交互 shell 变**静默**（prompt+服务进程被顶掉）=覆盖生效直接观察；haproxy/WebUI 无观察窗（本就静默）。
- **null 恢复被静默忽略**：`{"properties":{"start_command":null}}` 5/5 返回仍回旧值 `sleep 3600`；**必须传空串 `""`** → 归一化回 null（与 a/c 轮一致）。AAA-1 恢复后设备侧闭环：prompt 回归 + `grep -cE 'freeradius|tac_plus'`=3。
- **running 态拒绝复刻**：AAA-1 运行中改 environment → `Error executing tool`（MCP 无细节）；stop 后同参更新接受——a/c 轮 node_update 三姿势矩阵的第三组镜像复刻。

## 测试3 environment 分隔符定案（MCP 实测，本轮最大坑）

- **逗号串翻车实录**：`LAB_VAR=gns3lab,LAB_NUM=42,LAB_PATH2=/opt/lab` → 三 shell 节点 `echo "[$LAB_VAR][$LAB_NUM][$LAB_PATH2]"` → `[gns3lab,LAB_NUM=42,LAB_PATH2=/opt/lab][][]`——**整串成为 LAB_VAR 单变量值**，逗号不是分隔符。
- **换行分隔复测**：`LAB_VAR=gns3lab\nLAB_NUM=42\nLAB_PATH2=/opt/lab` → `V1=[gns3lab] V2=[42] V3=[/opt/lab]` 三节点全对。environment 分隔符=**换行**（a/c/d 三轮一致定案）。
- GNS3WebUI-1 追加式更新：`CONTROLLER_URL=http://host.docker.internal:3080\nLAB_…` 三 LAB 变量 + 原 CONTROLLER_URL 同活（envdump 实证）。

## 测试4 extra_hosts 分隔符定案（MCP 实测）

- **逗号串 5/5 直接被拒**：`labhost4a:192.0.2.44,labhost6a:2001:db8::44` stopped 态 properties 更新 → 全部 `Error executing tool`（比 environment 更严：校验层直接拒，无细节返回）；单条目 `labhost4a:192.0.2.44` 接受。
- **换行双条目 5/5 接受**：`labhost4a:192.0.2.44\nlabhost6a:2001:db8::44` → 容器内 `grep labhost /etc/hosts` → `192.0.2.44 labhost4a` + `2001:db8::44 labhost6a`（v4+v6 各一条）；AAA-1 补 `ping labhost4a` 名字解析成功（Network unreachable=无路由，hosts 条目本身已证）。
- GNS3WebUI-1 三条目（host.docker.internal + 两 labhost）envdump 全在。

## envdump 探针（haproxy/GNS3WebUI 取证通道，c 轮 Jupyter 探针的 telnet 静默镜像复用）

```
start_command = sh -c 'env > /labvol/envdump.txt 2>&1;
  echo ===HOSTS=== >> /labvol/envdump.txt;
  cat /etc/hosts >> /labvol/envdump.txt; sleep 3600'
```

探针即容器 CMD，在容器内执行：env 输出+hosts 全文落挂载卷 → node_file_get 宿主侧读回。一次取齐四项证据（env 注入 / hosts 注入 / CMD 覆盖被执行 / 卷对容器进程可见）。

- **haproxy-1 envdump 实录**：`LAB_NUM=42 / LAB_VAR=gns3lab / LAB_PATH2=/opt/lab` 三独立变量；`GNS3_VOLUMES=/etc/network:/etc/haproxy:/labvol`（GNS3 自动注入，冒号分隔，含镜像默认卷）；hosts 全文带 **`# GNS3_EXTRA_HOSTS_START/END` 标记**双条目；`GNS3_EXTRA_HOSTS` env 同步注入。
- **GNS3WebUI-1 envdump 实录**：LAB 三变量 + `CONTROLLER_URL=http://host.docker.internal:3080` 保留；`GNS3_VOLUMES=/etc/network:/srv/ui:/etc/nginx:/labvol`；hosts 三条目全在。探针用后 start_command `""` 恢复，两台恢复后服务照常（WebUI 见下指纹）。

## 测试5 extra_volumes（MCP 实测）

- `/labvol` 挂载 5/5（GNS3WebUI 显式追加=3 条整表替换语义，与 c 轮一致）；`node_file_write /labvol/keep.txt` 5/5 写入。
- 容器内侧证（3 shell 节点）：容器内 `cat /labvol/keep.txt` 读到文件 API 写入的原文 + `df -h /labvol` → `/dev/mapper/system-home 610G … /labvol` = **宿主 node 目录子树 bind 铁证**（文件 API=宿主侧视角，对挂载卷路径与容器互通）。
- 静默双台：envdump 落盘成功本身=容器进程写穿 /labvol 的活证；keep.txt 跨两轮 stop/start + close/reopen 全存活。
- GNS3WebUI 卷种子树可见（node_file_list 41 项）：srv/ui/index.html、etc/nginx 全树、certs 自签证书（首启生成）——模板自带卷持久层原样。

## 测试6/11 负对照 /tmp 分层语义定案（与 c 轮口径分层，两轮都对）

- d 轮任务用 **node_file_write 写 /tmp/ephemeral.txt** → 落宿主 node 目录 `tmp/`（文件 API 视角 5/5 存活，跨两轮重启+close/reopen 都在）；容器侧 3 shell 节点 `ls /tmp/ephemeral.txt` → **No such file**（/tmp 不在挂载表，容器从未见过）。
- **定案：文件 API 的 /tmp ≠ 容器 /tmp**。「close 清容器→/tmp 文件消失」的 ephemeral 判据只在**容器 FS 层**成立（c 轮 console 内写 /tmp 口径，实测 tmp 死）；经文件 API 写的 /tmp 是宿主侧工程文件，天然跨 close/open 存活——负对照的观测层必须与写入层一致。
- extra files（测试7）：root `rootfile.txt` + `sub/dir/note.txt`（子目录自动创建）5/5 写入+读回逐字一致；容器内可见性未复测（a/c 轮已定案=宿主侧工程文件，容器不可见）。

## 测试8–12 生命周期（MCP 实测）

- **T8（stop→start×2）**：3 shell 节点 `ENV=[gns3lab/42//opt/lab] H=2 K=written by…` 全保留 + 服务进程回归（radius/tacacs/dnsmasq/apache2 ps 复数）；haproxy/WebUI file API 侧 keep.txt/envdump 活。container_id 随每次 update/stop 循环变化=容器按需重建。
- **T9/T10（close→open）**：close 前 5/5 started；重开 5/5 **stopped**（不自启）；node_get 逐台复查 start_command/environment/extra_hosts/extra_volumes 全持久（GNS3WebUI 模板三件套+LAB 参数同在）。
- **T11（重开复查）**：5/5 node_start → 服务回归、env/hosts 进新容器、keep.txt 活（volume 持久）、extra files 宿主侧活；**GNS3WebUI 服务活性文件指纹**：`etc/nginx/conf.d/default.conf` created_at=本次启动时刻（nginx 启动重生成）→ 启动流程确实跑过。
- **T12**：node_stop_all → node_delete×5 全 success。

## 降级验证手段走通清单（本窗口重点）

1. **交互 shell console**（AAA/DNS/WordPress）→ echo/ps/cat/df 全量取证，最优先。
2. **envdump 探针**（haproxy/GNS3WebUI）：start_command 落盘挂载卷 + 文件 API 读回，静默镜像唯一设备侧取证路径（c 轮定案复用）。
3. **文件 API**：宿主侧 node 目录持久层，不依赖 shell/容器运行态；对挂载卷=容器侧互通。
4. **WebUI 活性指纹**：conf.d/default.conf 的 created_at=启动时刻。
5. **走不通**：console 日志验活（两类静默镜像零输出）；跨容器网络探针（未连链路容器无 IP 无路由）。

## 诚实边界

- haproxy/nginx **进程本身无容器内 ps 直接证据**（静默 console 拿不到，探针脚本未含 ps）：已有链=CMD 执行（envdump 在）→ 未覆盖时镜像默认 CMD 照常拉起 + status started + default.conf 重建（WebUI 专属）。如需钉死可重建节点加 `ps aux >> envdump` 变体，未做。

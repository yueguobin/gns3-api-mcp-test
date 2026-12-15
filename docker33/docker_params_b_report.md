# docker 模板节点参数机制轮（docker-params-b，12-15）

- **口径**：行为测试（不读 server 代码），全 MCP 接口，禁 docker CLI/shell 直查。5 模板 × 12 项 = 60 项：**58 PASS + 2 FAIL（均镜像侧机制，非 server 缺陷）**。
- **环境**：server 3.1（同日 a/c 轮同环境）。所有结果为 MCP 工具返回的实测输出（来源标注：MCP 实测）。
- **项目**：`docker-params-b = 555dc22d-8069-4987-9573-529965d0c724`（本轮新建，测试12 后节点已删、空场保留）。
- **节点**（沿用模板默认命名）：NetworkAutomation-1=ae5ec90b（console 5013）、Python-Go-Perl-PHP-1=6bf96fcd（5014）、CiscoPyATS-1=b8164d10（5015）、KaliLinuxCLI-1=c662ddbf（5016）、mcjoin-1=c9150ca3（5017）。
- **模板基线**（template_get 实测，五模板 start_command/environment/extra_hosts/extra_volumes 全空）：

| 模板 | image | console_type | 自带参数 |
|---|---|---|---|
| Network Automation | adosztal/network_automation:latest | telnet | 全空 |
| Python-Go-Perl-PHP | adosztal/python-go-perl-php:latest | telnet | 全空 |
| Cisco PyATS | gns3/pyats:latest | telnet | 全空 |
| Kali Linux CLI | gns3/kalilinux:latest | telnet | 全空（adapters=2） |
| mcjoin | troglobit/mcjoin:latest | telnet | 全空 |

## 12 项总表

| 测试 | NetworkAutomation-1 | Python-Go-Perl-PHP-1 | CiscoPyATS-1 | KaliLinuxCLI-1 | mcjoin-1 |
|---|---|---|---|---|---|
| 1 裸参数创建+启动+验活 | PASS（root shell，首针慢）¹ | PASS（root shell） | PASS（root shell /pyats） | PASS（kali zsh root） | **FAIL**（默认 CMD 秒退）² |
| 2 start_command 覆盖+恢复 | PASS（静默判据） | PASS（静默判据） | **FAIL**（任何非空覆盖秒退）³ | PASS（静默判据） | PASS（反向强证据：覆盖后才存活）⁴ |
| 3 environment 三变量 | PASS（echo） | PASS（echo） | PASS（echo） | PASS（echo） | PASS（labvol dump） |
| 4 extra_hosts 双条目 | PASS（grep 2 条） | PASS（同左） | PASS（同左） | PASS（同左） | PASS（hosts dump 标记块）⁵ |
| 5 extra_volumes /labvol | PASS（keep 跨重启活） | PASS（同左） | PASS（同左） | PASS（同左） | PASS（dump 法） |
| 6 负对照 /tmp 写入 | PASS（存在确认） | PASS（同左） | PASS（同左） | PASS（同左） | PASS（tmpdump） |
| 7 extra files | PASS（API 全通；容器内不可见）⁶ | PASS（同左） | PASS（同左） | PASS（同左） | PASS（同左） |
| 8 生命周期 stop→start×2 | PASS（全项复查过） | PASS（同左） | PASS（同左） | PASS（同左） | PASS（全项复查过） |
| 9 项目关闭（5/5 started 后 close） | PASS | — | — | — | — |
| 10 重开：stopped+参数持久 | PASS | PASS | PASS | PASS | PASS |
| 11 重开复查（volume 活/tmp 死） | PASS（tmp 消失） | PASS（tmp 消失） | PASS（tmp 消失） | PASS（tmp 消失） | PASS（reopencheck dump：env/hosts/keep 活、tmp 死） |
| 12 清理收尾（stop_all+delete×5） | PASS（已删） | PASS | PASS | PASS | PASS |

## 机制定案（本轮实测）

1. **更新时机门控 + 更新即重建**：容器重建类参数（start_command/environment/extra_hosts/extra_volumes）只能在节点 **stopped** 态以 `properties` 包裹 update（running 态报裸 `Error executing tool`，复现 4×）；更新成功即重建容器（container_id 每次 update 后变化，5/5）。与 a 轮 c 轮结论一致。
2. **恢复语义**：`properties: {start_command: null}` 被静默忽略（响应仍回旧值）；必须传 `""`，服务器规范化回 null（实测）。
3. **start_command 四种镜像命运**（本轮核心差异点）：
   - **NetAuto / PGP / Kali = CMD 替换**：覆盖 `sleep 3600` 重启后 console 有 tty echo 但零命令输出零 prompt（shell 被顶掉）；恢复 `""` 后 shell 回归（实测）。
   - **gns3/pyats = 任何非空 start_command 不可存活**：`sleep 3600`、`/bin/sleep 3600`、`/bin/bash` 三变体全部 start 回 success 后**秒退回 stopped**（各 2× 复现）；默认 null（bash shell@/pyats）正常。与 osixia OpenLDAP 同类但**更轻**：不卡 compute 侧状态，恢复 `""` 立即痊愈，无需 close/open 复位。疑似镜像 ENTRYPOINT 与 CMD 配对被拆（推断，行为学证据：三变体全灭 + 默认活）。
   - **troglobit/mcjoin = 默认 CMD 本身秒退**（无常驻前台进程）：node_start success 后立即 stopped，console 无通道；`sleep 3600` 覆盖是唯一保活手段——T2 反向 PASS（覆盖前后存活状态翻转即覆盖生效的最强证据）。
4. **environment / extra_hosts = 换行分隔字符串**：`"LAB_VAR=gns3lab\nLAB_NUM=42\nLAB_PATH2=/opt/lab"`、`"labhost4a:192.0.2.42\nlabhost6a:2001:db8::42"`，五模板全过（实测）。
5. **extra_hosts 注入机制**（mcjoin hosts dump 实证）：GNS3 在 /etc/hosts 追加 `# GNS3_EXTRA_HOSTS_START` / `192.0.2.42 labhost4a` / `2001:db8::42 labhost6a` / `# GNS3_EXTRA_HOSTS_END` 标记块——GNS3 管理的 hosts 文件，非 docker --add-host。
6. **extra_volumes = 宿主 bind 非命名卷**（实测）：容器内 `mount | grep labvol` 显示 `/dev/mapper/system-home on /labvol type xfs`（宿主 /home 分区设备），数据落宿主 node-dir/labvol（含 `.gns3_perms` 63B 标记），与 a 轮"整树 bind 自 node_dir"互证。
7. **file API = 宿主侧**（实测）：/file7-*.txt 与 sub/dir/note.txt 写入/读回/跨 close-reopen 持久全通；容器内 cat 根路径与 sub/dir 均 `No such file or directory`（5/5 同机制：容器只挂 node_dir 的 bind 子目录族——本轮实测 netauto 有 etc+root+usr、PGP 有 etc+root、pyats/kali/mcjoin 仅 etc；labvol/keep.txt 容器内可见作阳性对照）。
8. **生命周期三层复刻**（container_id 铁证，与 a/c 轮一致）：纯 stop→start×2 = 同容器重启（/tmp/ephemeral.txt 5/5 **存活**）；project close = 容器删除；reopen = 新容器实例（container_id 全换）+ 参数按存储 properties 重应用（/tmp/ephemeral.txt 5/5 **消失**、/labvol/keep.txt 5/5 存活、env/hosts 重应用 5/5）。
9. **mcjoin 无 shell 取证通道**（本轮探针姿势）：`start_command = sh -c '{…各 dump > /labvol/…} 2>&1; exec sleep 3600'` + extra_volumes /labvol → node_file_get 宿主侧读回，一轮取齐 env/hosts/keep/tmp 证据；dump 落 /etc 无效（容器 /etc 不 bind，只有 /etc/network bind——写 /etc/envdump.txt 后 node-dir/etc 无此文件实证），必须落 /labvol。
10. **NetAuto 首针慢**：每次容器重建后首个 console_exec 只有输入回显无输出（镜像 entrypoint 报 `chmod/chown: /usr/lib/systemd/system/system-systemdx2dcryptsetup.slice: No such file or directory` 噪声），第二针必过——勿判 FAIL。附带：PyATS 的 /labvol 下 `.gns3_perms` 属主 `ubuntu`（镜像默认非 root 用户），其余镜像 1000:1000/root。
11. **envdump 附带发现**：容器环境变量含 `GNS3_VOLUMES=/etc/network:/labvol`（GNS3 用 env 告知容器挂载集）。

## 项目级环（测试9–12，MCP 实测）

- 测试9：close 前 5/5 started，project_close 成功。
- 测试10：reopen 后 5/5 **stopped**（不自启）+ node_get 逐台复查 start_command（4×null + mcjoin sleep 3600）/environment/extra_hosts/extra_volumes 全持久。
- 测试11：逐台 start（PyATS null CMD 正常活、mcjoin sleep 3600 活）；4 shell 台 console 直验 + mcjoin reopencheck dump：env 3 变量/hosts 2 条/keep.txt 5/5 存活，/tmp/ephemeral.txt 5/5 消失（负对照成立：close 清容器→新实例）。
- 测试12：node_stop_all + node_delete×5 → node_list count=0。项目空场保留。

## 结论

- 参数机制主链路（换行分隔、stopped 态 update、`""` 恢复、宿主 bind、生命周期三分、file API 宿主侧、负对照）五模板全部成立，与 a/c 轮零冲突。
- 两条镜像侧红线入库：**gns3/pyats 不容忍任何非空 start_command**（与 OpenLDAP 同类、症状更轻）；**troglobit/mcjoin 默认 CMD 不能常驻**（必须覆盖保活）。使用这两模板时 start_command 策略须按镜像定制。

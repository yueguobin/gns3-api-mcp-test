# docker33 复测轮记录

| 轮次 | 被测 | 结果摘要 | 留证 |
|---|---|---|---|
| 12-08 glibc 轮 (run-103553/104113) | 67dde9ae5 + glibc busybox + init.sh su-fallback | AB 30/33（PGPP FIXED(C)；AAA FAIL-KNOWN(C)）；C 27 FIXED(E) + NFS/AAA/StoneWork 409；plain-restart 对 ev 节点 100% 毒且粘性 | out/run-20261208-103553、run-20261208-104113 |
| 12-08 musl 轮 (run-110742/110921/111325) | 67dde9ae5 + **musl busybox v1.38.0 static-pie**（进程 11:04 重启） | **AB 31/33、C 29/33**；AAA 全翻面；Fatal glibc 0/0；D 属主原生；E 唯一残留=NFS | 见下 |
| 12-08 b1b0 轮 (run-135334 + dcheck) | **b1b0bff4b** + init.sh 精简版 5480B（单路径 musl su，砍 SU_BIN 三级回退/CHOWN_BIN 偏好/farm 排除） | **AB 32/33、C 32/33、D 门全过，零 FAIL-NEW**；E 全修含 NFS；E2 修；唯一残留=perms 注释噪音（非致命） | out/run-20261208-135334、full-run-b1b0-135334.log、项目 matrix33-dcheck-b1b0=2a0ea8c9 |
| 12-08 de1f 轮 (run-154829 + dcheck) | **de1fd335b** + init.sh 5528B（perms 循环加 `#` 注释跳过=上轮唯一残留的修法落地） | 32 模板口径（排 NFS+NOS×3）：**AB 29 PASS+2 FIXED+1 FAIL-KNOWN、C 29 FIXED(E)+AAA+StoneWork、D 门 200/200、零 FAIL-NEW**；dcheck 属主原生全对、Fatal 0/0/0、噪音 0/0/0 | out/run-20261208-154829、full-run-de1f-154829.log、项目 matrix33-dcheck-de1f=cb37e101 |
| 12-09 3.1.0a8 轮 (run-155051 + dcheck×2) | **3.1.0a8 出包口径**（版本串无 dev 后缀；上轮 dev de1fd335b 之后 gns3server 较多更新） | 31 模板口径（StoneWork 已删+cEOS 已不在，总 36→34）：**AB 29 PASS+PGPP FIXED(C)+AAA FIXED(TPL)、C 31 FIXED(E)/FIXED(TPL) 全活全持久、D 门 200/200、零 FAIL-NEW**；dcheck 属主 9/9 原生、Fatal 0/0/0、噪音 0/0/0；**`.gns3_perms` 新增 `# gns3:` 注释行=行为学补证 init.sh 跳过修法** | out/run-20261209-155051、full-run-310a8-*.log、项目 matrix33-dcheck-*（见下） |
| 12-09 3.1.0a8 全量四阶段轮 (run-224838) | 同上，首次 AB+C+D+**E** 全链（31 模板口径，EXCLUDED 不变） | **AB 31/31、C 31/31、D 2/2 全 PASS；E 25/26——唯一 FAIL=P26 harness 解析 bug**（节点名带点：`Jupyter2.7-1` 的容器名 `GNS3.Jupyter2.7-1.<uuid>` split(".")[2] 取到 `7-1` 误判孤儿；rsplit 取末段修复，standalone 复跑 26/26 ALL-GREEN）；**服务器侧零真孤儿**（容器/项目/目录三查全净）；cleanup 204 静默 | out/run-20261209-224838、full-run-310a8-full-*.log |
| 12-09 3.1.0a8 全量五阶段轮 (run-230102) | 同上，**D 扩为 D1+D2**：D1 牺牲节点门不变 + **D2 逐模板 plain-restart 扫描**（复用 C 阶段节点，带 AB 参数+历经关开环，每只 stop→start，HTTP 200+容器活，settle 封顶 30s 就绪性归 C） | **AB 31/31、C 31/31、D1 2/2、D2 31/31、E 26/26 全绿零 FAIL**——E2 已修后同会话 plain-restart 对全部 31 模板无幺蛾子；cleanup 204 静默 | out/run-20261209-230102、full-run-310a8-D2-*.log、state_d2.json |
| 12-09 XRd 单独轮 (run-231859/233611，**挂起待续**) | XRd Control Plane（EXCLUDED 外单独口径）：新增 `xrd_test.py` 17 项 X01–X15（四参数+**XR commit 持久化标的** hostname xrd33+stop/关开/plain-restart 三环+契约+六面残留） | **探针通道未通，不出总账**：XR CLI 自动化四死路全实锤（见下节）；**通道无关项两轮全绿**：X03 四参数 nested 落位、X05 全 ok（含 xr-storage/config+disk1 挂载）、X07 运行态 PUT→409 compute_conflict、X05b extra_hosts 惰性 12-08 复刻、X05c Privileged=true、X05d 零 /hostvol；用户定策**转 netmiko**（telnet 化实证待做） | out/run-20261209-231859-xrd、run-20261209-233611-xrd、full-run-xrd-*.log |
| 12-10 XRd 终局轮 (run-152149-xrd) | 整树挂载修法（extra_volumes=["/xr-storage-shadow","/xr-storage"]）+ xrd_test.py 20 项 | **ALL-GREEN 20/20**：hostname 跨 close/open 存活、状态门控时序、六面残留零残留、全服零孤儿 | out/run-20261210-152149-xrd |
| 12-10 SRLinux 单独轮 (run-161739-srl-cli + run-162104-srl) | SRLinux（EXCLUDED 外单独口径）：新增 `srl_cli_test.py` T1–T6 通道单元 + `srl_test.py` 20 项 S01–S15（四参数 + **commit save 持久化标的** hostname srl33 → /etc/opt/srlinux/config.json 整树 bind + stop/关开/plain-restart 三环 + 契约 + 六面残留） | **通道单元 7/7 + 全链 20/20 一次 ALL-GREEN**：首启 CLI 可拨 14s、stop exit=143 优雅、commit save 宿主侧 config.json 写穿零 split-brain、关开环 hostname 存活、六面残留零残留、全服零孤儿 | out/run-20261210-161739-srl-cli、run-20261210-162104-srl |
| 12-13 vJunos L2/L3 轮 (vjunos-l2l3-test=ad9d2bce) | vJunos-router/switch 26.2R1.7（qemu×3 + VPCS×4，1R+2SW+4PC 拓扑）：模板落 netmiko_device_type=gns3_junos_telnet + 通道四测（MCP show/config、stock 直连）+ L2/L3 能力矩阵 + 语法/STP 探针 | **通道**：MCP show 通路 PASS、config 通路 netmiko_commit FAIL（server runner 侧）；stock juniper_junos_telnet 被白名单拒但**直连 console 15/15 ALL-PASS**（反推设备侧无问题）；node_console_exec 0.3s 节拍行分裂不可靠。**能力**：L2 4/4 PASS（VLAN/trunk/MAC/隔离）、L3 4/4 PASS（routed port/OSPF 5 邻接/lo0 互通/跨 VLAN e2e）、STP 不可用。**8 发现入库**（root-auth 强制/分页器滞留吞输入/行分裂/cmd_verify 死/config 残留/混血语法/静默失败两机制/server runner 线索），报告=vjunos_l2l3_report.md | docker33/out/run-20261213-223645-vjunos-stock-netmiko、224451-vjunos-l2cfg、224722-vjunos-l3cfg、*-probe |
| 12-13 vJunos MCP 复测轮 (server 868a20248, 白名单+juniper_junos_telnet) | 模板/节点 device type 切 stock juniper_junos_telnet + 凭据改走节点 default_username/default_password 字段（调用参数带凭据无效）+ MCP device 工具矩阵 M1–M5 | **M1/M2/M5 PASS**（出厂态 show 3/3 + 新 R1 复测；PC1 对照）、**M3 部分**（配置落盘+commit 设备侧实际成功 [commit 历史实证] 但 runner 报 netmiko_commit failed=假阴性，上轮 C1b 同因仍在）、**M4 FAIL**（带密码登录 runner 挂、本机 stock 同凭据 4.2s PASS）；**发现R1 顶格：vJunos 不扛硬关机**——on_close=power_off 后 cli 报 `libddl-access.so.1 not found` 全灭，删节点重建即愈（停机必须 request system halt）；R4：op 模式 show configuration=committed 非 candidate、run 前缀不支持、commit 过 root-auth 后回不去出厂态。报告=vjunos_mcp_retest_report.md | docker33/out/run-20261213-235354-vjunos-mcp-retest（8 session logs） |
| 12-14 netmiko 标记复测轮 (项目 netmiko-retest-1214=92162aa2, server fields 白名单修复版) | 12 个已标记 netmiko_device_type 模板（cisco_ios×7 + cisco_xr + gns3 自定义×3 + gns3_vpcs）+ fields 放开探针（netmiko_device_type/appliance_metadata） | **12/12 ALL-GREEN**：device_show_run 冒烟每台 show version+接口表全回；node 级继承可见；XRd 无分页滞留、cJunos 出厂凭据自动登录（上轮 M4 未复现）；IOSv 一处回显粘连 cosmetic；白名单 8 类型中 huawei/ruijie 无对应模板；fields 白名单修复实测生效（59 模板逐值与 12-13 裸 API 盘点一致）。报告=netmiko_retest_report.md | 项目 netmiko-retest-1214=92162aa2 保留 |
| 12-14~12-15 MCP device 工具执行器通验系列 (6 项目保留, 12-15 server 重启更新后) | 6 执行器逐台 config/show/温启持久化：gns3_vpcs_telnet(VPCS) + cisco_xr_telnet(XRd 24.4.1) + cisco_ios_telnet(IOU L3 改名轮) + gns3_arista_ceos_telnet(cEOS 4.37.0F) + gns3_nokia_srl_telnet(SRL v26.7.1) + gns3_cjunos_telnet(cJunosEvolved 26.2R1.7, 新执行器首发) | **六执行器 config/show/持久化全 PASS**；批内 hostname 真改名五连 IOS/XR/EOS/SRL/Junos 全 PASS（XR "Pattern not detected" 假阴性仅旧 server 版本=commit 时变 prompt 咬旧 pattern，判真凭回读）；平台坑=SRL commit stay 不落盘须显式 commit save + hostname 旁路假象 + [FACTORY] 横幅判据、XR 须手动 commit+尾部 end、EOS v6 brief 显示 Lo0、cJunos 自动 configure+commit 零假阴性；环境定案=server 重启关闭所有项目（auto_close=False 不防重启，Connection refused 先查项目/节点）；success=送达非采纳契约贯穿全系列 | 项目 vpcs-device-tool-1214=cf66d772、xrd-telnet-1214=6f0809a3、ios-hostname-rename-1214=0b3cbcba、ceos-device-tool-1215=f61730e3、srl-device-tool-1215=6b9d7668、cjunos-device-tool-1215=7481d1a0 保留 |
| 12-15 docker 参数机制 a 轮 (项目 docker-params-a=f63b1e78, MCP-only) | 5 docker 模板节点参数机制（Alpine/endhost/ipterm/webterm/Toolbox）×12 项 + 项目级 close/reopen 环（测试9–12） | **58 PASS+5△(同因 file API 容器可见仅 bind 目录)0 FAIL**；机制定案=environment/extra_hosts 换行分隔、恢复用 ""(null 被静默忽略)、running 态改容器类参数被拒、**容器生命周期三分**(node_update 重建容器 fs 清/纯 stop-start 同容器 /tmp 存活/close 清容器 /tmp 负对照 5/5 成立, container_id 铁证)、console_type=顶层字段(properties 内静默忽略)；镜像差异=endhost 默认 CMD init 后自退出(start_command 完全替换 CMD=唯一保活手段)、webterm 原 CMD 惧 telnet console 启动即死 2/2(vnc 稳定)、Toolbox 服务镜像 console 自带 bash、内置 bind 家族按镜像而异(endhost 有 etc/ssh+root/.ssh+data)；file API=宿主 node_dir 四层持久、labvol 桥接容器可见 5/5 | 报告=docker33/docker_params_a_report.md；项目空壳保留、节点 5/5 已删 |

## musl 轮定案（12-08）

- **缺陷 C 定案全修**：PGPP FIXED(C)；**AAA 全翻面 FIXED(TPL)**——机制：容器 `Tty=true + OpenStdin=true`，`starter.sh → exec bash -i` 永等 stdin 无 EOF = 常驻，musl su 链完整送达 Cmd；上轮"AAA 模板层 exit-0"定性作废。日志 `Fatal glibc` 计数 0/0。
- **AB 31/33**：28 PASS + PGPP + AAA；StoneWork 维持 FAIL-KNOWN(TPL)（模板 `/root/stonework-gns3-startup.sh` 缺失，127）；OpenLDAP slapd miss = 并发下全新 bootstrap >75s 的探针假阳（活体 slapd UP，3890/6360 监听），settle 已调 120。
- **C 29/33**：27 FIXED(E) + AAA + OpenLDAP；IOL×2 persist 假阴已修（no_shell 镜像走宿主侧验证：ADVTEST_ENV 在 Config.Env、advfile33.txt 落地 configs/）。
- **缺陷 D 确认修复**：perms 全真路径零 /hostvol，属主=镜像原生（freeradius 101:101、tacacs 0:0、network 1000:1000）。注释噪音源头仍在（SKIP_INIT 的 perms 带 `# gns3:` 注释行），INIT 容器本轮 0 例报错，非致命。
- **缺陷 E 唯一残留 = NFS-ImageServer**：模板基线 ev = 宿主绝对路径 `/home/yueguobin/GNS3/images`（镜像目录空壳仅 .gns3_perms）；干净 stop → 关项目 → 开项目 → start 409 `helper … failed (exit 1): `（stderr 空串）；跨两轮构建 3/3 确定性复现；真 images 目录属主 1000:1000 未动。IOL（SKIP_INIT 不经 helper）带 ev plain-restart 200 = 免疫佐证。
- **Phase D 门**：Alpine params plain-restart 409 = E2 未修（预期）；纯模板 200。

## b1b0 轮定案（12-08 下午，build b1b0bff4b + init.sh 精简版）

- **全绿轮**：AB 32/33（30 PASS + PGPP FIXED(C) + AAA FIXED(TPL)；StoneWork 维持 FAIL-KNOWN(TPL)）；C 32/33（31 FIXED(E) + AAA；StoneWork 同上）。**零 FAIL-NEW**——init.sh 砍掉 su 三级回退链/CHOWN_BIN 偏好/farm applet 排除、收敛为单路径 `exec /gns3/bin/busybox su` 后无回归。
- **缺陷 E 全修**：上轮 3/3 确定性残留 NFS-ImageServer（宿主绝对路径 ev）本轮 C 相 FIXED(E)，且独立复验第 2 次关开环 stop→close→open→start 200 alive（nfsd-up）= **2/2 干净通过**。
- **缺陷 E2 修**：Phase D 门 Alpine params plain-restart 200（上轮 409）+ webterm pure 200。
- **缺陷 D 复确认**：perms 真路径零 /hostvol；属主镜像原生（freeradius 640:101:101、tacacs 644:0:0、network 1000:1000）；Fatal glibc 计数 0/0/0（PGPP/AAA/OpenLDAP）。
- **唯一残留（非致命，转作者）**：init.sh perms 恢复循环仍不跳过 `#` 注释行——NFS 容器日志每次启动出现两条解析错误 `chmod: : No such file or directory` / `chown: unknown user/group  volume not provided by the image`（种子端对镜像不存在的卷写入注释行）。修复建议：读循环跳过 `#` 开头行。服务与真目录均无影响。
- 留证项目 `matrix33-dcheck-b1b0 = 2a0ea8c9`：NFS-1（关开环复活证）+ AAA/PGPP/OpenLDAP 活体（Fatal=0、属主原生证据）。

## de1f 轮定案（12-08 傍晚，build de1fd335b + init.sh 注释跳过版）

- **口径变 32**：用户点名排除 NFS-ImageServer + 3 NOS（cEOS/XRd Control Plane/SRLinux 本在排除表），matrix.py `EXCLUDED` 已固化该口径；模板 ID 经重部署未变。
- **被测变化**：init.sh 5480→5528B，perms 恢复循环加 `case "$PERMS" in "#"*) continue ;; esac`——正是 b1b0 轮唯一残留（注释噪音）的建议修法；其余与 b1b0 相同（单路径 musl su）。
- **全绿复刻**：AB 29 PASS + PGPP FIXED(C) + AAA FIXED(TPL)；StoneWork 维持 FAIL-KNOWN(TPL)；C 29 FIXED(E) + AAA + StoneWork 同上；D 门 Alpine params 200 + webterm pure 200。**零 FAIL-NEW**。
- **dcheck（项目 matrix33-dcheck-de1f = cb37e101，AAA/PGPP/OpenLDAP 三活体）**：Fatal glibc 0/0/0；INIT 日志 chmod/chown 噪音 0/0/0；属主镜像原生——radiusd.conf 640:101:101、tac_plus.conf 644:0:0、etc/network 755 1000:1000、slapd.d 与 openldap-data 700:911:911（宿主侧 ls 内层 Permission denied=未 chown 给 server 用户的旁证）；freeradius/slapd 进程活。
- **注释噪音修复未在行为学上受证**：本口径内所有 .gns3_perms 均 0 注释行（噪音源在 NFS/IOL 类种子），且 NFS 被排除——修法已静态确认在部署件里（init.sh:48），行为验证需单独起 NFS 节点，待作者侧或用户点头。
- **StoneWork 模板已删（12-08 晚，用户操作）**：docker 模板 36→35，harness roster 下轮自动变 31。定性留档：上游 registry（grossmj 2021-10 入库，Pantheon.tech 维护）× 上游镜像漂移——`/root/stonework-gns3-startup.sh` 引用是 2021 年写入，现镜像（2023-08 构建）已不带该脚本 → 127 必死；PANTHEONtech/StoneWork 仓库已归档（archived=true，末次 push 2026-07），用户决定弃用。历轮 FAIL-KNOWN(TPL) 记录保留为历史。

## 3.1.0a8 轮定案（12-09，出包口径部署 + gns3server 较多更新后复测）

- **被测变化**：版本串 `3.1.0.dev8+de1fd335b` → `3.1.0a8`（无 dev 后缀=出包口径）；docker 模板总数 36→34（StoneWork 上轮已删、cEOS 已不在）；**本轮实测口径 31 张**，EXCLUDED 口径不变（SRLinux/XRd CP/cEOS/NFS，后两者已不存在仅表内空置）。
- **全绿复刻**：AB 29 PASS + PGPP FIXED(C) + AAA FIXED(TPL)、params 全落位 nested PUT；C 31 全 FIXED(E)/FIXED(TPL)、全活全持久（marker/config/env 三查全 ok，IOL×2 宿主侧口径）；D 门 Alpine params plain-restart 200 + webterm pure 200（E2 修保持）。**零 FAIL-NEW**。IOL×2 容器内 MISSING（无 shell）与 Network Automation extra_hosts MISSING 为上轮同款镜像层噪音，逐字节复刻。
- **`.gns3_perms` 注释行 = 行为学补证（本轮新发现，非缺陷）**：新构建对 extra_volumes 一律写 `# gns3: volume not provided by the image` 注释行进 .gns3_perms（三活体每只 1 行；上轮口径内为 0 行、注释行只见于 NFS/IOL 种子）——恰好补上 de1f 轮悬案：**init.sh 注释跳过修法首次受行为学验证**（注释行在场 × INIT 日志 chmod/chown 噪音 0/0/0）。`/opt/advtest33` 行本身仍 `755:1000:1000` 正常生效。
- **dcheck（两跑：run-155534 脚本 own 表路径 bug 手工补齐取证后删项目；run-155813 修正版 ALL-GREEN）**：Fatal glibc 0/0/0；INIT 噪音 0/0/0；属主 10/10 native——tac_plus.conf 644:0:0、radiusd.conf **现位于 /etc/freeradius/3.0/**（640:101:101，de1f 轮记录未带路径，本轮定案）、freeradius 顶目录 2751:101:101（=perms 记录）、etc/network 755:1000:1000 ×3、slapd.d 与 openldap-data 700:911:911（内层 ls Permission denied 旁证复现）、/opt/advtest33 755:1000:1000。
- **harness 变更**：新增 `dcheck.py` 固化三活体证据流（OWN 表按 mount destination 精确匹配；注释行计入正常、仅 noise>0 才判缺陷）。
- **harness 简化（12-09 晚，用户决定）**：**FIXED/FAIL-KNOWN 基线标记机制退役**——缺陷 C/D/E/E2/TPL 周期已全修全验，verdict 改二元 PASS/FAIL+fail_reason；删 BASELINE 字典+classify/defect_tag/expected_tag 三函数，REGISTRY 删 StoneWork 条目、AAA 摘 expect_fail，Phase D 门输出纯 PASS/FAIL(HTTP…)。三模板冒烟（Alpine/haproxy/FRRDocker）AB/C/D 全过。历史标签语义保留在本文件历轮记录中。
- **清理测试补课（用户审计三点：清理测试/目录核查/响应体检查，均成立）**：①受控清理测试——带运行 Alpine 节点的项目直接 DELETE：**204+空响应体**（服务器静默成功，无警告消息通道）、容器/目录/项目列表三查全净；②事后核查历史两笔删除（2bb21b44 带运行态强删、c6557f2b 停后删）目录均已被服务器摘除；③matrix.py cleanup 改为打印非空响应体+非 204 告警。注意本部署 server stdout=/dev/pts/5 不落盘，历史日志无法回查，响应体是唯一消息通道。清理总账：证据项目 c6557f2b 已删、14 个孤儿容器（2 周~2 月旧项目）清零、孤儿 project-files 目录 bb08f2d2(50M)+e372c16e 删除（**e372 残 584K 容器属主文件需 sudo**）、GNS3.* 容器 0。历史 dcheck 项目（b1b0/de1f）作者重部署时已清——服务器侧证据清零，历史以 out/ 产物+本文件为准。
- **Phase E 新增（12-09 晚，用户点名补全生命周期：增删改查/错误告警消息/删除后残留）**：先 21 探针（P01–P21）curl 逐接口抓状态码+完整响应体定型"正确长什么样"→ `API_CONTRACTS.md` 契约基线 → matrix.py 新增 `--phase E` 23 项断言（正向生命周期 201/204 空体、负路径 404 code 体系 node_not_found/project_not_found/not_found、422 validation_error/unprocessable_content、409 compute_conflict、未知属性 200 静默丢弃、残留三查、全服孤儿扫描）。**E 全绿 23/23**。
- **契约定型中的两个反转（教训入库）**：①首轮探针按节点 uuid grep 容器名=空转（容器名=GNS3.<节点名>.<项目uuid> 不含节点 uuid），误判"stop 移除容器"——按名字匹配复测定案 **stop 后容器 Exited(137) 驻留**（SIGKILL 强停），驻留容器由节点/项目 DELETE 清理；②harness `api()` HTTPError 路径把错误响应体包成 `{"message":"<原始JSON>"}` 双包裹不解析 → Phase E 首跑 8 假 FAIL——已改 json.loads 优先。另：错误 message 内嵌服务器源码路径 traceback 帧（dev checkout 签名）、compute 注册名=字面量 `unknow.localhost (controller)`（DB 数据非代码 typo），两者均不入断言锚点。
- **Phase E 首跑即抓 harness 自身两 bug**（双包裹 + P19-21 第三腿拼成嵌套路由 `/projects/{已删pid}/<uuid>` 得通用 not_found，应为顶层），修正后 standalone E 全绿；`--only` 两模板全流程 AB+C+D+E 集成验证通过。
- **深度残留审计（用户追问"server 返回完成≠真清理"后升级，E 23→26 断言）**：六落盘面与 API 响应独立核查——projects/ 树 find 字符串级 0 命中、容器 0、docker 匿名卷零增量（docker rm 不带 -v 的盲区）、控制器 DB `~/.config/GNS3/3.1/gns3_controller.db` 内容级 grep 已删 uuid 0 命中（阳性对照活项目命中 1）、全局状态目录 0、延迟 15s 复查仍 0。新增 P24（延迟深挖+DB 内容）/P25（匿名卷增量）/P26（孤儿扫描，原 P23 顺位）；发现顺带修掉 P25/P26 间 out 变量复用 bug。Phase E 26/26 ALL-GREEN。
- **全量四阶段轮（22:48）抓 P26 第三个 harness bug**：容器名 `GNS3.<节点名>.<项目uuid>` 中**节点名可含点**（模板 "Jupyter 2.7" → 消毒后节点名 `Jupyter2.7-1`，空格删、点保留）——`split(".")[2]` 取到 `7-1` 把自家主项目容器误判孤儿；定案解析规则=**项目 uuid 永远取 `rsplit(".",1)[-1]` 末段**。修复后 standalone E 复跑 26/26。该轮 AB/C/D 31+31+2 全 PASS、服务器侧零真孤儿（容器/项目/目录事后三查）、cleanup 204 静默。

## XRd 单独轮挂起定案（12-09 深夜，探针通道问题，未出总账）

- **背景**：用户点名 XRd 单独跑；matrix.py EXCLUDED 排除它，新增 `xrd_test.py` 单独口径（17 检查 X01–X15，复用 matrix.py 成熟件：api 错误信封/merged 合并语义/残留函数）。XR 持久化标的升级：configure `hostname xrd33` commit + show-run 正控——比 advtest marker 更狠，直接压 `/xr-storage` 契约（usage 文档明言 committed config 跨 stop/start 持久）。
- **XR CLI 自动化四条死路（全部实测，知识入库）**：①GNS3 console（docker_exec）：login 在 Password: 前 flush 预输入（12-08）；②`xr_cli.sh -c` 一次性参数：漏到 bash 执行（12-08）；③`docker exec -i` 纯管道喂 stdin：`tty-infra` 拒绝——XR CLI 强制 TTY（12-09）；④pty 桥接但 login 前预灌输入：同样被 flush（12-09 pty 首测，Username: 差一拍）。pty 半通实况：`User Access Verification` ~30s 出现（xr_cli.sh 会话初始化 ~30s），admin 发入后 Password 不出、无回显=输入未被消费。
- **通道无关项两轮复验全绿**（通道坏了不冤枉节点）：X01/X02 建项目建节点契约、X03 四参数 nested PUT 落位（模板基线 firstboot.cfg+xr-storage 卷+24 网卡 env 未顶掉）、X05 四参数容器内+宿主侧全 ok（marker/advfile33.txt/env/xr-storage 两卷挂载）、X05b extra_hosts 惰性=12-08 同款（env 携带、/etc/hosts 无条目、HostConfig=null）、X05c 容器 Privileged=true（模板字段 null=appliance/服务端侧补，复确认）、X05d `.gns3_perms` 零 /hostvol、X07 运行态 extra_configs PUT→409 compute_conflict、X08 stop→容器驻留 exited。
- **用户定策=转 netmiko（下轮入口）**：~~server device 工具链（netmiko/nornir）要求 `console_type=telnet`——源码 `get_gns3_device_port.py:122` 明拒 docker_exec~~ **【12-10 更正：此前提已过时——PR #3283（d5a0ca711，12-09 合并）"allow docker_exec consoles in the netmiko device tools" 已放行 telnet+docker_exec 双通道】**；当时模板 console_type=docker_exec（GNS3_CONSOLE_CMD/GNS3_CONSOLE_RESIZE 仅被 docker_exec 路径消费，`compute/docker/vendor_docker_vm.py:515`）。**旧模板时代 netmiko cisco_xr_telnet 全流程可用**（device_config_send/device_show_run 自动登录 admin/cisco，见记忆 xrd-node-device-config）。实际走的下轮步骤：stop→顶层 PUT console_type=telnet（容器重建）→start→netmiko 登录跑通后回填 xrd_test.py 的 xr_cli()。/xr-storage 持久化 ⇒ 换 console_type 不丢已 commit 配置；首启种子 admin/cisco 仅 storage 空时生效。
- **netmiko 直连要点**（读 server 源码定案）：host=console_host（0.0.0.0 时取 controller）、port=node console_port、device_type=cisco_xr_telnet、netmiko_device_type 来自模板字段（非 tags）。

## XRd CLI 通道定案（12-10，netmiko 全通 6/6）

- **前提更正（用户指出）**：server device 工具链经 **PR #3283**（d5a0ca711，12-09 合并）已同时放行 `telnet` 与 `docker_exec` console——"源码明拒 docker_exec"是读旧源码得出的过时结论。本 harness 的 telnet 化仅是**直连 netmiko 拨号的自身前提**（xr_cli 直连拨号走 telnet 语义），非工具链限制；走 server device 工具链/MCP 的话 docker_exec 现在可直接用（免 telnet 化的备选通道）。
- **新测试件 `xrd_cli_test.py`（T1–T6）ALL-GREEN**：T1 telnet 化、T2 netmiko 登录（47s）、T3 show version、T4 show-run 可取、T5 configure/hostname/commit/end、T6 show-run 含 hostname xrd33 正控。**XR CLI 自动化通道定案=netmiko cisco_xr_telnet**，四死路（console flush / -c 漏 bash / 纯管道 tty-infra / pty 预灌 flush）就此封存。
- **通道配方（三修定案）**：①建节点后 **顶层 PUT `{"console_type": "telnet"}`**——console_type 是节点顶层字段（同 name/console 一类），nested properties PUT 返回 200 但**静默无效**（GET 复核抓出）；②netmiko 4.7.0 异常类已改名（NetmikoAuthException 不存在）→宽捕获 Exception；③启动后轮询 netmiko 登录（20s 拍）直至成功。
- **实测时序**：XR CLI 就绪 **<48s**（12s 首试认证失败=XR 未就绪，47s 第二拍中）——模板 usage 文档"2-3 minutes to boot"过度保守，用户口径 10-20s 成立。
- **XR 24.4.1 commit 输出契约**：`时间戳行 + 新提示符`，**不吐 "Commit complete" 字样**——提示符当场变新 hostname（`xrd33(config)#`）；断言以提示符推进 + show-run 正控为准。
- **本轮三连修全部由测试自身抓出**（先跑后断言原则）：nested PUT 静默无效、异常类改名、commit 输出假设错误。
- **留证**：项目 `matrix33-xrd-cli-101200 = cda8018c-17ac-470e-819b-51f6664baddb` 运行中（console 5001，hostname xrd33 已 commit）；历轮废项目（e86f68b6 嵌套 PUT 版、b06fea77 断言版）已删。

## XRd 持久化调查与修法定案（12-10，单元测试链 + 官方文档对照）

- **17 项全链两跑（netmiko 通道版）**：15/20 绿——X01–X07、X10–X15 全过（含六面残留审计零残留）；X08/X09 FAIL。X09 = 我的流程 bug（close 的停机不同步：轮询 90s 容器未 exited，start 撞上停机流程被 SIGKILL 137）→ 已修：close 前显式 stop。X08 = 重启后 CLI 登录全败 → 引出下面的调查链。
- **单元纪律（用户两次纠正后确立）**：一次只测一个功能点，先诊断后修，不追求大而全。unit1–unit5 + xrd_cli_test 六个单元逐步闭环。
- **单元 1（console 语义）**：GNS3 telnet console = 直播流不回放——晚连接看不到历史输出；不喂输入 tty 无任何输出。
- **单元 2/2b（真凶现形）**：netmiko 标准 telnet_login 在静默 console 上必死；裸 socket 回车戳探出重启后 console 实况 = **"NO root-system username is configured" Administrative User Dialog**——XRd 的初始管理员对话框，不是登录页。X08 的 `AuthenticationException` = netmiko 把 `Enter root-system username:` 当登录提示喂了 admin，对话框回 `% Entry must not be null.`。
- **回车探测登录类 `xrd_telnet.py`**（仿 server custom_netmiko/vpcs_telnet.py）：`\n`×4/轮 ×3 轮戳醒 tty，按响应分支（Username: → 登录 / XR 提示符 → 直通），注册 device_type `gns3_xrd_telnet`。netmiko 4.7 类名 `netmiko.cisco.cisco_xr.CiscoXrTelnet`（旧路径 cisco_xr_telnet 模块已不存在）。
- **根因链（官方文档对照后定案，此前 root-lr→root-system 修法作废）**：①官方 knobs 表：`XR_FIRST_BOOT_CONFIG` 只管首启、`XR_EVERY_BOOT_CONFIG` 每次开机（首启时前者在则后者被忽略）；②官方 compose 教程：持久化 = 一个卷挂 `/xr-storage/` 整树，day-0 = bind `/etc/xrd/startup.cfg`（无需 env）；③对话框出现条件 = 无配置启动，root-lr 用户即可跳过（教程明文）——与组名无关，用户判断正确。
- **单元 4（every-boot 实测，用户否决）**：env 换 XR_EVERY_BOOT_CONFIG → 对话框消失、登录 OK，但 **commit 的 hostname 重启丢失（prompt 回 ios）**——every-boot 是覆盖式（每次开机 startup = 种子文件）。用户裁定不可接受（"重启就覆盖，实验还怎么做"）。
- **镜像结构实锤（split-brain 根因）**：`/xr-storage/` 全是符号链接（config/disk1/log/scratch → `/xr-storage-shadow/*`），真根 = `/xr-storage-shadow`（config/disk1/log/scratch 四目录都在，**log 也在 shadow 下**）。仓库 .gns3a 作者本意 = 整树挂两个根；线上模板（躲 log 农场的设计）挂 `/xr-storage/{config,disk1}` 两个子目录——**恰好挂在符号链接位**：bind 挂载点遮掉符号链接 → XRd 按 shadow 原层写 → bind 收空。单元 3 实测宿主侧仅 .gns3_perms、容器侧镜像原始内容，两侧对不上。
- **修法定案（单元 5 三验全过）**：`extra_volumes = ["/xr-storage-shadow/config", "/xr-storage-shadow/disk1"]`——真根子目录，bind 不遮链接，`/xr-storage/config → shadow/config → 宿主` 链路恢复；/proc/mounts 旁证实挂。重启后无对话框 + username admin 在 + **hostname xrd33 存活（prompt=xrd33）**。log 留镜像层（零持久化价值，12-08 自愈实验已证），关机速度顾虑保留。
- **模板修复**：线上模板 extra_volumes 换成 shadow 版（env 不动：XR_FIRST_BOOT_CONFIG 首启种子 + storage 扛重启，组合正好）。存量节点 storage 从未写入，重建节点即受益。
- **netmiko 直连补充要点**：stop 为同步调用（用户实测 ~10s 返回 200 且容器已 exited——XRd 停机 40s 级是 GNS3_STOP_TIMEOUT 宽限，非 API 等待）。

## XRd 终局定案（12-10，整树挂载 ALL-GREEN 20/20）

- **shadow 子目录修法被推翻（用户改模板整树挂载后全链验证）**：xrd_init 引导时把 `/xr-storage` 的符号链接替换为真实目录（单元实测：镜像里 `lrwxrwxrwx` → 引导后 `drwx`）→ XRd 持久化写入全落容器层 → 任何子目录挂载收不到数据（宿主侧仅 .gns3_perms，commit 后零增长）；容器层扛得住 plain restart（X08 假象）扛不住 close 的容器 destroy（X09 hostname 丢）。**唯一正解 = `extra_volumes: ["/xr-storage-shadow", "/xr-storage"]` 整树挂载**（.gns3a 作者本意 = 官方 compose 姿势 `xr-1:/xr-storage/`）。用户改模板后全链 **20/20 ALL-GREEN**。
- **引导后 /xr-storage 体量实测**（单次引导，模板原生零手术节点）：config 520K（真配置 CIOC）/ disk1 24K / **log 22M**（syslog-ng 农场，继续涨）/ scratch 56K。log 代价缓解：Cisco 内建 `xrd_filecleanup.sh` + `XR_DISK_USAGE_LIMIT`（默认 6G）；停机态宿主侧清 log/scratch 安全（12-08 自愈实验已证，配置无损）。
- **harness 侧定案**：①状态门控时序（每步 204/200 后轮询真实状态到目标态 + 落定缓冲，不 sleep 猜时机）；②console_type 禁止手术（docker_exec 原样，改 telnet 容器起不来——当日全部引导失败测试均跑在动过手术的节点上）；③netmiko cisco_xr_telnet 直连节点 console 端口（docker_exec console 同为 TCP telnet 语义，每连接新会话）；④close 前显式 API stop（close 内部 stop 走立即 kill 分支跳过优雅关机）；⑤X09 挂载断言改为模板驱动（不写死路径）。
- **流程教训（当日三次栽坑）**：预抓状态全数过期（c2 容器名 / console 端口 / 模板假设）——每步动作后必须重取活状态；结论先标注实测/推断成色再出口；单元纪律 = 一次一个功能点（用户两次纠正后确立）。
- **XRd 全生命周期终局**：增删改查契约（201/404 code 体系/409/未知属性静默丢弃）、plain-restart、关开环、XR commit 持久化（hostname 跨 close/open 存活）、四参数、六面残留审计零残留、全服零孤儿——ALL-GREEN。留证产物 out/run-20261210-152149-xrd。

## 留证项目（GNS3 服务器上）

- `matrix33-dcheck-de1f = cb37e101`：de1f 轮证据（三活体：属主原生 + Fatal=0 + 噪音=0），**现存**
- `matrix33-dcheck-b1b0 = 2a0ea8c9`：b1b0 轮证据（NFS 关开环复活 + 三活体），项目现存；节点容器历经 15:30 前后重部署状态不确定
- musl 轮留证（226a97f6 / ad2ff34d）与全量轮项目 400ca658：作者 12:26–12:41 重部署时统一清空；对应证据以 `out/` 产物与本文件为准

## SRLinux 单独轮定案（12-10，通道单元 + 全链一次全绿）

- **测试件**：`srl_cli_test.py`（T1–T6 通道单元，项目保留）先行 → `srl_test.py`（S01–S15，20 断言）全链，单元纪律（通道先通再上全链）照 XRd 先例执行——本轮通道三坑全部由单元先行抓出，全链首跑即 ALL-GREEN。
- **通道定案（netmiko gns3_srl_telnet = NokiaSrosTelnet 最小子类）**：
  - ①模板 `netmiko_device_type: nokia_sros_telnet` **实测可用**（用户指正后实证）：SR OS 驱动能拨 SR Linux，因为两者共享 `A:...#` 提示符形态；其 session_preparation 发的 SR OS 系 environment 命令（`environment console width 512` 等）在 sr_cli 上 Unknown token，纯噪音无害。
  - ②**唯一必要改动 = telnet_login 终结符放宽**：BaseConnection 默认 `pri_prompt_terminator=r"#\s*$"` 行尾锚定，而 sr_cli prompt 尾巴永远跟着 ANSI 转义（`A:root@srlinux#\x1b[15D...`）→ 20 轮耗尽 → `NetmikoAuthenticationException("Login failed")`。修法 = 子类改 `#[^\n]*$`（[^\n]* 吃同行 ANSI）。**教训：修复前的偶通有记录在案 = run-154500-srl-cli（用户手跑，T2 登录 4s PASS 后 run 中断无 state.json）——TCP 分块运气，不可复现的通过不是通过。**
  - ③docker_exec console 服务端语义（vendor_docker_vm.py `_LazyExecTelnetServer` 源码定案）：exec(GNS3_CONSOLE_CMD=sr_cli) **首连接才拉起**、全客户端**广播共享一个 sr_cli 会话**（与 XRd 的每连接新会话不同！）；CLI 退出（quit/300s idle 登出）后 exec 死亡，**下一连接重建全新 exec**。跨连接共享 candidate 状态=同源；多轮探针把会话状态污染后，静置等 idle 登出即可重置。
  - ④console_type 保持 docker_exec 原样禁手术（XRd 终局口径同款）。
- **schema 定案（v26.7.1-554，build g78ed635f70a）**：hostname 叶子在 **`/system/name/host-name`**（tree /system 实证 `+-- name → domain-name/host-name`）；`hostname`/`host-name` 直挂 /system 根均 Unknown token（错词枚举列表里连 host* 都没有）。candidate 进入态 pwc=`[ system ]`（factory 期形态），绝对路径命令（`/system {`）免疫；首次 commit 后 [FACTORY] 横幅消失。skill 里 88 天前的配置模板没碰过 hostname，此路径为本轮新定案。
- **commit save 回显契约**：`Saved current running configuration as initial (startup) configuration '/etc/opt/srlinux/config.json'` + `All changes have been committed. Leaving candidate mode.`，prompt 当场变新 hostname（`A:root@srl33#`）。正控三查 = `info from state /system name`（`/system/name` 斜杠路径在 info 命令上被拒、**空格分隔 `/system name` 和 `system name` 均可**）+ prompt + 宿主侧 config.json。
- **持久化载体零 split-brain**：模板 extra_volumes 整树挂 `/etc/opt/srlinux` → commit save 后宿主侧 `project-files/docker/<nid>/etc/opt/srlinux/config.json` 直接含 `"host-name": "srl33"`——与 XRd（符号链接被引导换成真目录 → 必须整树挂）不同，SRL 无引导期目录替换戏法，模板原生整树挂载即正解。
- **全链 20/20 与 XRd 的差异点**：①stop exit=**143**（优雅 SIGTERM）vs XRd 137 SIGKILL——SRL 对 plain stop 天然优雅，XRd 的"close 前显式 stop 刷盘"刚需对 SRL 保守沿用（S09 显式 stop 仍保留）；②首启 CLI 可拨 **14s**（XRd 48s）温启 14s；③extra_hosts 惰性（env 死信 + /etc/hosts 无条目 + HostConfig=null）与 Privileged=true（模板 null 服务端补）与 XRd 同款复刻；④六面残留零残留、全服零孤儿。
- **留证**：通道项目 `matrix33-srl-cli-161739 = b3e6fad4-8254-4996-b35d-075ae0ec3431`（console 5001，hostname srl33 已 commit）保留；全链项目跑完自动删净。另存用户手建项目 `matrix33-srl-cli-154500 = 7af2518d`（SRLinux-1 运行中，console 5000，本轮调查期间多次作探针靶），处置待用户定。

## ios7telnet 双栈拓扑轮定案（12-14 晚，7×cisco_ios_telnet 全用上）
- **拓扑**：项目 `ios-telnet-dualstack-1214 = 482e02b4`（7200/3725/IOU-L3/IOL-XE/IOSv 环形 + IOU-L2/IOL-L2 汇聚段 + VPCS）。OSPFv2+v3 双栈 6 邻接全 FULL（含 VLAN10 段 R3–R5 穿双交换机），loopback 跨环 v4/v6 互 ping 全 100%，PC1 v4 gw+R1 lo 5/5、v6 SLAAC→R1 lo 5/5。报告见 `out/ios-telnet-dualstack-1214/report.md`。
- **链路管道静默死亡 → 终局定案：SW2↔PC1 NIO 路径问题**（本轮最大发现）：SW2↔PC1 双向黑洞而链路/端口/RSTP/MAC 表全"正常"；抓包铁证（pcap/ 下：SW2-PC1 链只有 PC1 出向 ARP 零回程，SW1-SW2 链 R3 echo 正常穿越）。计数器先兆=SW2 e0/1 collisions 累积 + reliability 180/255 + 输入广播终生 1 个；修后复发=EXCESSCOLL + v6 ND 断 + v4 ARP 到 SVI 断。**排除法定案**：同一 PC1 同一手动 v6 地址直连 R3 e0/2 全绿（v4 gw/v6 ND/v6 e2e 5/5），走 SW2 全断——PC1 栈无问题，docker-IOL↔VPCS 管道背锅。SW1/SW2 拆链隔离，PC1 改直连 R3（终态拓扑）。**修复顺序铁律：改链路（删/建）之后必须重启 VPCS 重绑 uBridge UDP 端点**；首发死因未定位。回显两形态降级观察：dynamips 提示符碎片=间歇未复现、IOU/IOL 双提示符=netmiko 补发回车正常行为（用户指正）；VPCS 无 ip6 命令、IPv6 走 `ip`（冒号地址/auto/`show ipv6`/`clear ipv6`）——我原判"VPCS 语法缺陷"有误（用户源码级佐证）。原始回显数据 `out/ios-telnet-dualstack-1214/transcripts-evidence.md`。
- **持久化 workaround 实测成立（修正用户指正）**：`config_commands` 内嵌 `["end", "write memory"]` 即可在 device_config_send 本体落盘——runner 只在开头进一次 conf t，列表中途 `end` 退回 exec 后 wr 合法（SW2 实测 [OK]，startup-config 回读 hostname/vlan 在，NVRAM overwrite [confirm] 被正常吃掉）；裸传 wr 不内嵌 end 才 7/7 Invalid input。最终 7/7 全部经 device_config_send 落盘。设备未就绪推送=我未先 show version 探就绪（其余 6 台探过全干净），操作顺序问题非工具缺陷；success=送达契约再次验证（已知设计勿再报缺陷）。
- **工具小坑**：node_update dynamips 属性必须 `{"properties":{...}}` 包裹（裸传 slot1 静默忽略）；device_show_run 允许 ping（source/repeat 均可）可当只读探针；IOU/IOL 无 `show interfaces counters` 简写。
- **平台噪声**：R2-R3 CDP duplex mismatch（dynamips 半双工默认）无影响；IOSv 本机启动 ~4min；transcript 回显截断/IOU 双 echo 均 cosmetic 不影响落位。
- **我方过程错误**：/30 编址拿路由器号当主机位（设备正确拒收 Bad mask）；Loopback0 漏 `ip ospf 1 area 0`（v4 黑洞 v6 正常对照定位）。
- **IOU L2 替换实验定案（用户提出）**：同拓扑同配置同 PC1，docker IOL-L2 换成 IOU L2（qemu iou，新节点 66cc54cb 保留 SVI 10.0.35.2/fd00:0:35::2）——PC1→SW2 SVI v4/v6、过路→R3 v4/v6、e2e 全 5/5，SW2 两口 0 collisions/0 errors/reliability 255（IOL 同口曾 311），OSPFv2+v3 VLAN10 邻接恢复，原设计拓扑全恢复全绿。**OPEN-1 收窄：锅=docker-IOL 管道（iol-runner unix-socket NIO↔VPCS），IOU-L2 qemu 路径干净**；待办=cEOS↔VPCS 对照、docker-IOL↔路由器对照（见 pending-issues）。细节坑：新建节点默认名 IOU-SW-1 需 stop 态改名；换链后 PC1 必重启；SVI 刚建完立即测会 ARP 竞速假失败（等几秒即好）。

## MCP device 工具执行器通验系列定案（12-14~12-15，六执行器逐台 config/show/持久化）

- **系列口径**：单节点单项目跑全套路（project_create → node_create/start → device_config_send → device_show_run 回读 → node_stop/start 温启持久化），六执行器 config/show/持久化全 PASS。项目全保留（UUID 见上表行）。
- **改名子线（批内 hostname 真改名）**：IOS（IOU-R-1→IOU-T1，立即应用制）/ XR（ios→XR-T2，commit 时才变 prompt）/ EOS（cEOS-1→CEOS-T1，立即应用制）/ SRL（srlinux→SRL-T1，commit stay 制）/ Junos（re0→CJ-T1，commit 当场变）——**五连全 PASS**。XR 的 "Pattern not detected: 'RP/0/RP0/CPU0:ios.*'" 假阴性**仅旧 server 版本**：机理=批尾校验咬会话初旧 prompt 而 XR 在 commit 时才应用 hostname 改 prompt（批内实际全部执行且已 commit，判真凭回读）；12-15 server 重启更新后复测 status=success，且新版 runner 批尾自发补 `configure terminal`+`commit`（重复 commit 回 "No configuration changes to commit" 无害）。
- **XRd**：自动登录 admin/cisco 进 configure terminal；`commit` 必须手动发（runner 不代发）、config_commands 结尾带 `end` 否则后续 device_show_run 裸 show Invalid input。
- **cEOS**：write memory → "Copy completed successfully."（/mnt/flash bind 持久）；`show ipv6 interface brief` 接口列显示缩写 `Lo0` 而 v4 brief 是 `Loopback0`——`| include Loopback` 在 v6 brief 必回空，用缩写或直查接口；config-agent 回空竞态本轮未复现（旧结论仍以重试轮询为正控）。
- **SRL（坑最多）**：执行器自动 enter candidate private + 批尾自发 **`commit stay`**（只进 running 不落盘，温启即丢）——**持久化必须把 `commit save` 显式作为批次最后一行**（回显 `Saved ... '/etc/opt/srlinux/config.json'` + node_file_list 见 config.json = 落盘硬证据）；**hostname 旁路假象**：不落盘温启后 host-name 仍新（SRL 同步进容器 Linux hostname，容器层 stop/start 不清）但其余配置全丢——判持久化看 `[FACTORY]` 横幅（消失=非出厂启动）+其余配置回读，prompt/hostname 存活≠持久化；首调 config_send 冷 attach 报 "Failed to enter configuration mode"（docker_exec 首连竞态）原样重试即成功；config_send 结束停最后命令上下文，show 必须绝对路径/`info from state`；批内带 commit save 时尾随 commit stay 报 Parsing error 但 status 仍 success（尾命令报错被吞）。
- **cJunos（gns3_cjunos_telnet 新执行器首发）**：模板标记已从 gns3_junos_telnet 换成 **gns3_cjunos_telnet**（server 给 cJunos 单开模块）；自动 `configure` → 逐条 `set` → 自动 `commit`（"commit complete"），**vJunos 式 netmiko_commit 假阴性未复现**；"static hostname is already set" hint 只是 OS hostnamectl 旁注，CLI 面零分叉（show version `Hostname: CJ-T1`、prompt 均已变）；config_send 结束停 config 模式，show_run 自动归回 op 模式跑裸 show；温启持久化走 /home/evo VM 磁盘 bind 全恢复；show 探针首连一次通（无 SRL 式冷 attach 竞态）。
- **环境定案**：**server 重启关闭所有项目**（auto_close=False 只防客户端断连不防重启）→ 节点停、device 工具 `[Errno 111] Connection refused`——恢复=project_open → node_start（XRd ~2.5min）；已 commit 配置靠 /xr-storage 存续。另：MCP 重连后 node_stop 用 UUID 报错、用名字成功（毛刺，零影响 node_get 同 UUID 可通，绕过即可）。
- **工具契约贯穿**：success=送达非采纳（不判设备侧），判真凭回读；工具 description 仍滞后（executor 清单未列 gns3_cjunos_telnet）。

# guest docker 服务真用性轮报告（2026-12-16 晚）

项目 `gusets_docker_feta_test = daffd4af-a928-49eb-8dfa-ee071bc54120`（**保留**，用户预置 Cloud1+Switch1；本轮 18 个 guest 节点测试后已全部删除，auto_close 已恢复 true）。

背景：gns3-server docker 权限/属主系列（a539a7941…40887c14d：privileged 显式档位、宿主路径 bind、真实路径直连、ownership contract、auto/strict 档、注释行跳过、sysctls、单文件 bind）落地后，用户关心 guest 模板"里面的服务是不是真的还能使用"。机制项已被 a–e 参数轮+privtest 轮盖满，本轮砍成**纯服务轮**，判据全面升级：**必须拿到协议层正面应答，进程在跑/端口在听不算 PASS**。

## 拓扑与编址

```
宿主机(virbr2=192.168.101.1/24, curl/dig/ldapsearch/ssh/nc)
   │Cloud1 virbr2 口
 Switch1(e24)──e0–e17──18×guest docker
```

- 全程 MCP 接口 + 宿主机只读客户端；docker CLI 仅用于只读 inspect 取证（先例：12-09/12-10 出包轮）
- IP 按镜像可用工具配置：`ip addr add`（WordPress/Alpine/ipterm/Ubuntu/Toolbox/OpenLDAP）/`ifconfig`（DNS/AAA/NetAuto/PGPPHP/PyATS）/python ioctl SIOCSIFADDR=0x8916（Kali，无 ip 也无 ifconfig）
- 4 个无 shell 节点用 start_command 包裹配 IP：`sh -c "ip addr add …; exec 原CMD"`（haproxy/GNS3WebUI/Jupyter×2）；endhost 用 `/bin/sh` 保活后手动 `/usr/sbin/sshd`
- 原始 CMD/Entrypoint 来源：`docker image inspect`（haproxy Cmd=`/usr/sbin/haproxy -fdV /etc/haproxy/haproxy.cfg`；web-ui Entrypoint=`/docker-entrypoint.sh` Cmd=`nginx -g 'daemon off;'`；jupyter×2 Cmd=`sh -c jupyter notebook --allow-root --no-browser /opt/notebooks`）

| # | 节点 | 模板 | IP | Switch口 | console |
|---|---|---|---|---|---|
| 1 | WordPress-1 | WordPress | .101 | e0 | telnet |
| 2 | haproxy-1 | haproxy | .102 | e1 | telnet(静默) |
| 3 | DNS-1 | DNS | .103 | e2 | telnet |
| 4 | AAA-1 | AAA | .104 | e3 | telnet |
| 5 | OpenLDAP-1 | OpenLDAP | .105 | e4 | docker_exec |
| 6 | GNS3WebUI-1 | GNS3 Web UI | .106 | e5 | telnet(静默) |
| 7 | Jupyter-1 | Jupyter | .107 | e6 | http |
| 8 | Jupyter2.7-1 | Jupyter 2.7 | .108 | e7 | http |
| 9 | endhost-1 | endhost | .109 | e8 | telnet |
| 10 | mcjoin-1 | mcjoin | （组播无需 IP） | e9 | telnet(curses UI) |
| 11–18 | Alpine/ipterm/UbuntuGuest/Toolbox/NetAuto/PGPPHP/PyATS/Kali | 工具箱类 | .111–.118 | e10–e17 | telnet |

## 服务判定总表（判据=协议层回环）

| 节点 | 探针与证据 | 判定 |
|---|---|---|
| WordPress-1 | 宿主 curl 80 **200** + 443(-k) **200**（apache+PHP+MySQL 全链） | ✅ PASS |
| haproxy-1 | 默认 cfg 宿主 curl=**503**（无活后端）；start_command printf 覆写 cfg 挂 WordPress(.101:80) 后端 → 宿主 curl **200**×2（转发链闭环） | ✅ PASS（配后端后） |
| DNS-1 | dnsmasq PID908 UDP53 监听；宿主 dig **超时无应答**（根因 `--local-service`）；去参重启后宿主 `dig @.103 testlab.local` → **192.168.101.99** | ✅ PASS（修配置后） |
| AAA-1 | freeradius+ tac_plus 双守护；radtest testing123 **静默丢包**（radius.log: invalid Message-Authenticator, Shared secret is incorrect）；**secret=gns3** 下 Access-Request→**Access-Reject** 正常回（127.0.0.1 与 192.168.101.104 双路）；tac_plus `:::49` LISTEN 但 v4 连接全 REFUSED | ✅ PASS(RADIUS)/⚠️(TACACS+ v4 不可达) |
| OpenLDAP-1 | slapd 监听 **3890/6360 非标端口**（389 必 Can't contact）；宿主 `ldapsearch :3890 -b '' -s base` → `namingContexts: dc=example,dc=org, result: 0 Success`；stop/start 后补 IP 复测全通 | ✅ PASS |
| GNS3WebUI-1 | 宿主 curl 80 **200**（占位页"no build artifact present"= 新节点正常态） | ✅ PASS |
| Jupyter-1 | 宿主 curl 8888：302→/tree，/login **200** | ✅ PASS |
| Jupyter2.7-1 | 同上 302→/tree，/login **200** | ✅ PASS |
| endhost-1 | 默认 CMD init 自退（a 轮已知）；`start_command=/bin/sh` 保活+手动 sshd；宿主 BatchMode ssh → `Permission denied (publickey,password,keyboard-interactive)`=sshd 协议应答（无凭据属预期） | ✅ PASS |
| mcjoin-1 | **当前 troglobit/mcjoin 默认 CMD 自跑+加组 225.1.2.3**（curses UI uptime 连续计数）——b 轮"默认 CMD 秒退须 sleep 保活"红线**已过时**；**监听端口=UDP 1234**（/proc/net/udp 0x04D2），经典 join 生效（/proc/net/igmp eth0 已入组）；同桥 Kali python 经典 join 接收器 3/3 收到跨桥组播（见勘误节） | ✅ PASS（网络面全通；mcjoin 自身 socket 收包怪癖见勘误4） |
| Alpine-1 | apk-tools 3.0.9 + busybox 1.37 + nslookup 工具链 | ✅ PASS |
| ipterm-1 | 跨容器 curl→WordPress **200** + dig 可用（本身也是万能客户端） | ✅ PASS |
| UbuntuGuest-1 | apt 3.2.0（无 python3，镜像定位如此） | ✅ PASS |
| Toolbox-1 | Ubuntu 20.04 + curl；shell 可用 | ✅ PASS |
| NetAuto-1 | Python 3.8.5 + ansible 2.9.6 | ✅ PASS |
| PGPPHP-1 | py3.5.2 / go1.6.2 / perl5.22 / php7.0.33 四语言各跑一条 | ✅ PASS |
| PyATS-1 | pyats 26.10（pip show；`pyats --version/version` 均只出 Usage 属 CLI 形态） | ✅ PASS |
| Kali-1 | nmap 7.99 + Python 3.14.7 | ✅ PASS |

**17/18 PASS，1 个 ⚠️（TACACS+ v4 不可达，镜像侧绑定问题）；零个权限/属主回归。**（勘误节后 mcjoin 升 PASS，组播数据面全通）

## 机制定案（本轮新钉）

1. **GNS3 统一注入 Entrypoint=/gns3/init.sh**：docker inspect 铁证（haproxy 容器 Entrypoint=["/gns3/init.sh"]；web-ui 容器 Entrypoint=["/gns3/init.sh","/docker-entrypoint.sh"] 链式前置，原 CMD 作参数）——start_command 覆盖不会绕过 perms init。
2. **start_command 按 shlex 切 argv**：首翻车实录——裸 `ip addr add …; exec haproxy …` 被切成 `["ip","addr","add",…,"eth0;","exec",…]`，`;` 黏进 token 全废（4 节点 IP 全不通）；单引号组（`'daemon off;'`）被正确合并为一个 token 证明是 shlex。修法=`sh -c "…"` 包裹（与 d 轮 envdump 探针用法互证）。
3. **容器带 NET_ADMIN（auto tier）**：18/18 `ip addr add`/ifconfig/python ioctl 全成功；无特权标记。
4. **手动 IP 不持久**：OpenLDAP stop/start 后宿主查询失联，实因容器重启=新 netns 清掉手动 IP（slapd 本体 LISTEN 正常）——重启后须先补 IP 再探服务。
5. **.gns3_perms 自愈实锤**：OpenLDAP `etc/network/.gns3_perms` 首启 **0 字节**（seed 跑在镜像填充 interfaces 之前，40887c14d self-heal 场景）；stop/start 后自动填成 8 行 `mode:uid:gid:path`（644/755:1000:1000）——ownership contract 按设计工作。
6. 项目 auto_close 默认 true，批量测试前须 project_update 关掉（中途 web UI 断开会关项目清容器）。

## 服务侧发现（三类假活 + 两个真缺陷）

**三类"假活"（端口在听/进程在跑，但不通）——协议层回环探针的价值所在：**

1. **DNS `--local-service`**：镜像启动参数 `/usr/sbin/dnsmasq … --local-service` 只答本机查询 → 外部（宿主/其它容器）查询全部无应答（127.0.0.1 则答 REFUSED——resolv.conf 空、无上游，转发类查询 REFUSED 属默认态）。去掉参数重启即愈。
2. **LDAP 非标端口**：slapd `-h ldap://:3890 ldaps://:6360`——打 389 永远 Can't contact。ROUNDS 表 12-08 musl 轮已记 3890/6360，本轮从宿主侧复证并取 namingContexts 正面证据。
3. **RADIUS 密钥**：freeradius 在跑且应答，radtest 用 `testing123` 会被静默丢包（radius.log：invalid Message-Authenticator, Shared secret is incorrect）；真实密钥 `secret = gns3`（clients.conf 与 tac_plus.conf 同）——用对密钥立即拿到 Access-Reject 正常应答（steve 用户未配，Reject=协议闭环）。

**两个真缺陷/限制（镜像/拓扑侧，非 server 权限机制回归）：**

4. **~~builtin ethernet_switch 不转发组播~~ → 勘误见下节：此结论错误**，原"证据"系测试方法假阴性（MCP console 会话不重叠 + mcjoin 实际监听 UDP 1234 而探针全打 5000）。
5. **TACACS+ v4 不可达**：tac_plus 绑 `:::49`（tcp6）但宿主/ipterm/容器内 v4 连接全 REFUSED——`/proc/sys/net/ipv6/bindv6only=0` 也无效（疑 socket 级 IPV6_V6ONLY）。v4-only NAS 客户端用不了，v6 路径未测。

**镜像状态更新：** troglobit/mcjoin 当前镜像默认 CMD 已自跑加组——b 轮（12-15）"默认 CMD 秒退须 sleep 3600 保活"红线**过时**，镜像侧已修/已换版本。

## 勘误（12-16 深夜追查，用户以代码级分析质疑"发现4"后复测翻案）

用户指出 builtin ESW 实现为每节点一个内核网桥（vlanfiltering on，multicast_snooping 全链路零引用→内核默认 0→普通 IP 组播按未知帧泛洪；link-local 01:80:c2:00:00:00–0f 由 ubridge br_enslave_if() 写端口 GROUP_FWD_MASK=0xfffd 透传；PAUSE 由内核硬丢）。复测全部证实，原"发现4"推翻：

**交换机机制实测（全部与该分析吻合）**
- 桥实体 = `gns3acdeae`（gns3+交换机节点 UUID 前 8 位），4 口 brif：3×容器 veth（gv<uuid>e0p0）+ Cloud 口 gns3acdeae-24；全部 FORWARDING、mcast_flood=1、group_fwd_mask=0xfffd、access VLAN1（VLAN 域无嫌疑）
- 旋钮（sysfs 路径在 `bridge/` 子目录）：multicast_snooping=0、multicast_querier=0、stp_state=0、vlan_filtering=1
- **STP BPDU 跨拓扑透传实锤**：宿主 virbr2 的 STP（bridge-id 8000.52:54:00:e8:cd:0a，每 2s BPDU）经 Cloud→Switch→容器全程可见于 ipterm tcpdump——0xfffd 生效的直接证据
- **v6 组播泛洪**：ping6 ff02::1 拿到 2 应答+2 重复（ipterm/mcjoin 内核回包）
- **v4 组播泛洪翻案**：ipterm 容器内**后台 tcpdump**（零时序歧义）捕获 `192.168.101.113 > 225.1.2.3.5000: UDP` 完整帧——泛洪工作正常
- **端到端收包闭环**：Kali python 经典 `IP_ADD_MEMBERSHIP`（imr_interface=本机 IP）+bind :1234 → 跨桥 3/3 收到 UbuntuGuest 的组播 UDP（GOT×3，UDP InDatagrams=3）

**原判据为何错（方法论教训，两条都足以独立造成假阴性）**
1. **MCP console 会话不重叠**：node_console_exec 一次调用=独占完整会话，"并行"的工具调用实际顺序执行——前台 `timeout 12 tcpdump` 的旁听窗从未与发送方会话重叠，全部零帧是时序假象。修法=**容器内 nohup 后台 tcpdump**（跨会话存活）或计数器差分。
2. **mcjoin 监听端口=UDP 1234 不是 5000**：/proc/net/udp 显示 `00000000:04D2`；全部探针打 5000/5001 → 帧到了 mcjoin eth0（设备 rx 差分 +21）但 UDP 层 InDatagrams 恒 0，计数器当然不动。
3. 链路层逐层差分法（本轮钉案的手法）：brport rx/tx 计数差分 → 容器 /proc/<pid>/net/{dev,igmp,snmp,udp} 容器 netns 视角 → 逐层定位"帧死在哪一层"。mcjoin netns 里帧到达 eth0（rx+21）→ 进 ip_rcv（InReceives+3）→ 静默消失（IgnoredMulti=0 非"未加组"路径、InDelivers=0），而同环境经典 join 的 Kali 全通——指向 mcjoin 应用侧 socket 配置（疑 V3/SSM join 语义或 socket 选项），网络面无罪。mcjoin 自身 socket 收包怪癖留作镜像侧待查项，不影响服务判定。
4. 附带发现：交换机 ubridge.log 有 110 条历史 `Error configuring kernel: No such file or directory`（nl.c:243 netlink 事务 ENOENT，18 链路建删时序竞态遗留），计数稳定不增长，与组播问题无关；宿主沙箱缺 `bridge`/`ebtables`/`nft` 二进制（PATH 外 /usr/sbin 有 ebtables/brctl），sysfs 直读可替代。

## 环境改动与清理（如实记录）

- 测试期间：项目 auto_close 改 false（测后已恢复 true）；18 节点级 start_command 覆盖（haproxy=IP+cfg 覆写挂 WordPress 后端、GNS3WebUI/Jupyter×2=IP+原 CMD、endhost=/bin/sh）；DNS-1 /etc/hosts 加 `testlab.local` + dnsmasq 去 --local-service 重启；mcjoin-1 adapters=2（eth1 未接线，因 Cloud 端口 409 放弃直连对照）；18 节点手动 IP。**全部为节点级/容器内改动，模板零改动。**
- 清理（本轮末）：18/18 guest 节点已删（含容器），Cloud1+Switch1 保留，项目还原 auto_close=true。容器随节点删除，手动 IP/hosts 条目/haproxy 覆写 cfg 一并消失。
- 复跑指引：同项目拉 guest 节点接 Switch1 空闲口，按上表配 IP（重启后先补 IP）；RADIUS 探针带 `secret=gns3`；LDAP 打 3890。

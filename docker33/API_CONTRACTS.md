# docker33 API 契约基线（3.1.0a8，12-09 实测探针 P01–P22）

Phase E 断言的依据。**先定性"正确长什么样"，再判对错**——每条都是本机 3.1.0a8 实测抓取的状态码+响应体结构，非转述。探针原始输出存 `out/probe-20261209/`。

## 正向生命周期

| 探针 | 接口/场景 | 状态码 | 响应体契约 |
|---|---|---|---|
| P01 | POST `/projects` 正常 | **201** | project obj：`name/project_id/path/status:"opened"/filename:"<name>.gns3"/created_by:"admin"/auto_close/…` |
| P03 | GET `/projects/{pid}` | 200 | project obj（同上） |
| P04 | POST `/projects/{pid}/templates/{tid}` 建节点 | **201** | node obj：`node_id/name/status:"stopped"/console/console_type/compute_id/node_type:"docker"/properties…` |
| P07 | PUT 节点 `properties.bogus_prop` | **200** | **未知键静默丢弃**（响应 properties 无该键），合法键照常生效——PUT 不做严格 schema 拒绝 |
| P08 | POST `nodes/{nid}/start` | 200 | node obj，`status:"started"` |
| P10 | POST `nodes/{nid}/stop` | 200 | node obj，`status:"stopped"`；**容器以 `Exited (137)` 驻留不移除**（SIGKILL 强停；首次探针用节点 uuid grep 容器名=空转误判"被移除"，12-09 晚按名字匹配复测定案）——持久性全靠 bind mounts，容器层留待 delete 清 |
| P11 | DELETE 停止态节点 | **204** | **空体**；驻留容器移除；`project-files/docker/<nid>/` 目录**服务器侧一并摘除** |
| P15 | DELETE **运行态**节点 | **204** | 空体；强制删除；容器/目录零残留 |
| P16 | POST `/projects/{pid}/close`（空项目） | **204** | 空体 |
| P17 | POST `/projects/{pid}/open` | 200 | — |
| P18 | DELETE `/projects/{pid}` | **204** | **空体**（静默成功，无警告字段）；`projects/<pid>/` 目录摘除+容器清零 |

## 负路径（错误消息结构）

| 探针 | 场景 | 状态码 | 响应体契约 |
|---|---|---|---|
| P02 | POST `/projects` 缺 name | 422 | `{"message": <含 traceback 帧>, "code":"validation_error", "details":{"errors":[{"loc":["body","name"],"msg","type":"missing"}]}}` |
| P05 | POST templates/坏 UUID | 404 | `{"message":"Template '…' not found","code":"not_found"}`（无 details） |
| P06 | PUT extra_configs 缺 target | 422 | `{"message":"HTTP error 422 received from compute 'unknow.localhost (controller)' for request PUT …: {\"detail\":[{\"type\":\"missing\",\"loc\":[\"body\",\"extra_configs\",0,\"target\"],…}]}", "code":"unprocessable_content"}`——**controller 包装 compute 错误**，结构化 detail 以 JSON 字符串嵌在 message 里 |
| P09 | PUT **运行态**改 extra_configs | 409 | `{"message":"\"<name>\" must be stopped to change extra_configs: the container is recreated and changes made inside it are lost","code":"compute_conflict"}` |
| P12/13/14 | GET / DELETE / start **已删节点** | 404 | `{"message":"Node ID <uuid> doesn't exist","code":"node_not_found","details":{"node_id":"<uuid>"}}`（三操作同构） |
| P19/20/21 | GET / DELETE 已删项目、DELETE 从未存在 UUID | 404 | `{"message":"Project ID <uuid> doesn't exist","code":"project_not_found","details":{"project_id":"<uuid>"}}`（三操作同构，第三条必须是**顶层** `/projects/<never-exist-uuid>` 路由） |

## 残留契约（P22/P24/P25/P26 —— 核查的是文件系统真相，不信 API 的 204）

**原则：server 返回"完成"≠清理完成**（异步/部分清理/bug 都可能），所有残留检查落在宿主文件系统与 docker 实况，与 API 响应相互独立。12-09 深度审计 6 面全净（节点级+项目级，即时+延迟 15s 双查）：

| 落盘面 | 检查方法 | 结果 |
|---|---|---|
| `projects/` 树 | `find -iname "*<pid/nid>*"` 字符串级（抓预期路径之外的残渣） | 0 命中 |
| docker 容器 | 按全名 `GNS3.<节点名>.<项目uuid>` 匹配（uuid grep 会空转） | 0 |
| docker 匿名卷 | `docker volume ls` 删除前后快照 diff（`docker rm` 不带 -v 会留 dangling，API/项目目录均不可见） | 零增量 |
| 控制器 sqlite DB | `grep -ac <uuid> ~/.config/GNS3/3.1/gns3_controller.db` 内容级（阳性对照：活项目命中 1） | 已删 0 命中 |
| 全局状态目录 `~/.local/share/GNS3` | find 字符串级 | 0 命中 |
| 异步完成 | 删除后延迟 15s 全部复查一遍 | 仍 0 |

- 节点级落盘面全景（Alpine 四参数启动态）：`project-files/docker/<nid>/{etc/network(+.gns3_perms+interfaces),opt/<ev>(+.gns3_perms),configs/etc/<cfg>,ubridge.log}`——全 bind 卷，无匿名卷；删除时整目录摘除
- 孤儿判定基准（P26）：`projects/` 下目录 ∈ `GET /projects` 的 project_id 集合；`GNS3.*` 容器名第三段 ∈ 活 project_id 集合

## 环境观察项（非缺陷，记录备查）

1. **422 message 内嵌服务器源码路径 traceback 帧**（`File "/home/yueguobin/myCode/GNS3/gns3-server/gns3server/api/routes/controller/projects.py", line 236, in create_project`）——本机部署直接跑用户 checkout，dev 模式签名；出包部署下此路径会变，断言时**只锁 message/code 结构，不锁路径内容**。
2. **compute 注册名字面量 = `unknow.localhost (controller)`**——控制器 DB 里的历史数据（源码 grep 无 "unknow" 字符串），出现在 P06 类包装错误消息里；同样不可作断言锚点。
3. docker 节点 stop 后容器 `Exited (137)` 驻留 ⇒ 持久性全靠 bind mounts 而非容器层；驻留容器由节点/项目 DELETE 清理。**教训**：容器存在性检查必须按完整名 `GNS3.<节点名>.<项目uuid>` 匹配——按节点 uuid grep 容器名永远空结果，会产生"已移除"的空转误判（首轮探针即栽在这上面，12-09 晚名字匹配复测纠偏）。
4. 建节点模板 ID 必须完整 UUID（截断 8 位 = 404 not found）。

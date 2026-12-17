# docker 绑定宿主目录 ro/rw 探针轮（12-17）

**背景**：历史上 ro/rw 只在 12-07 docker-direct-binds 分支栈冒烟时测过（手动轮，无 out/ 产物），现行 3.1.0.dev9 从未复验。本轮两段式：v1 探针 + v2 合语法复测（v1 定性被用户两次纠正后重做）。

**环境**：server 3.1.0.dev9+8118fdaac（controller 127.0.0.1:3080，OAuth2）；Alpine Linux 模板 `3904a231`；MCP-only + docker inspect 只读 + 宿主侧取证。

## 设计语法（权威来源 = server 自吐 OpenAPI 契约）

| 字段 | 契约 |
|---|---|
| `extra_volumes` 条目 | `host:container[:ro]`，**两段路径都必须绝对路径**；无后缀=隐式 rw；**无 `:rw` 写法** |
| `allow_host_binds`（server settings） | 允许 host:container[:ro] 形态绑宿主路径（配置=True） |
| `host_bind_roots` | 限制宿主源根目录（空=任意） |

注：分支时代的独立 `volumes` 参数在 dev9 schema 不存在（节点 PUT 200 静默丢弃、模板/节点字段表均无）——12-07 的 ":ro 生效" 载体就是 extra_volumes 的 host:container[:ro] 语法。

## v2 合语法结果（全绿）

| 检查项 | 结果 |
|---|---|
| Mounts 解析 | `host:container:ro`→`RW=false`；`host:container`→`RW=true`；宿主源目录自动创建 |
| ro 容器侧写 | 内核拒：`Read-only file system` |
| ro 宿主→容器 | 写穿可读（单向喂） |
| rw 双向写穿 | 容器→宿主、宿主→容器均闭环 |
| stop→start（re-establish） | 挂载原样 + 数据存活，helper 干净 |

## v1 语法外输入行为学（非缺陷定性）

- 不满足"两段绝对路径"的条目（相对路径 `/labvol:ro`、语法外 `:rw` 后缀三段式）整串落字面路径分支：宿主建带冒号目录、Mounts Dst=整串、RW=true。
- 两段式相对+后缀串在**停后再启**（re-establish）时 ownership helper 必炸：`409 exit 125, docker: invalid mode: /hostvol`（2/2 复现；首启能过；单变量隔离=两段式必炸）。
- **`/hostvol` = EVE-NG 遗留串复活实锤**：12-08 缺陷 D 的清剿只修了 perms 路径，helper 路径仍有残留。仅语法外输入可触发，合语法用户碰不到——健壮性附注，是否报作者待用户定。

## 复盘（诚实边界）

1. v1 全部输入在语法外，"字面透传"是正常分支行为，不构成"flag 被吞"发现（用户纠正①）。
2. v1 中 abs-ro start 成功后未 inspect Mounts 即跑下一实验，证据链断裂，导致错误定案"ro 无载体"（v2 推翻）。
3. "用户确认从来无 :ro 语法"系错误归因——用户原话是"rw 不需要显式添加，ro 需要显式添加"（用户纠正②）。教训入库：探参数语法先查 `/openapi.json` schema description；引用用户口径逐字核对。

## 现场

两项目均 discarded（75d73b04 / 89cac7e6）、节点 4/4 已删、宿主测试目录 /tmp/gns3-bindmode{,2} 已清、模板零改动。证据= `out/run-20261217-bindmode/evidence.md`。

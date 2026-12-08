# docker33 — docker-direct-binds 分支 33 模板回归 harness

一个通用管线 + 每模板声明式探针（`matrix.py` 顶部 `REGISTRY`）+ 已知缺陷基线（`BASELINE`）。
每次复测自动输出四态分类，直接回答"哪些缺陷翻面了、有没有新回归"：

| 判定 | 含义 |
|---|---|
| `PASS` | 管线+探针全过 |
| `PASS(was-known)` | 基线内预期失败点这轮过了（无显式标签） |
| `FIXED(tag)` | 上轮已知失败这轮通过 → **修复验证**（tag=C/D/E/F/TPL） |
| `FAIL-KNOWN(tag)` | 以基线缺陷签名失败 → 已文档化缺陷，非新问题 |
| `FAIL-NEW` | 无基线匹配的失败 → **新回归，优先上报** |

## 用法

```bash
python3 matrix.py                                  # 全量 33 模板 A+B+C，跑完自动清理
python3 matrix.py --only "OpenLDAP,FRRDocker"      # 单/少模板快测
python3 matrix.py --phase C --project <uuid> --state out/run-xxx/state_ab.json
python3 matrix.py --keep                           # 保留现场（楔死取证用）
python3 matrix.py --workers 6                      # 并发（默认 4，别开大——helper 有竞态史）
python3 matrix.py --phase D --project <uuid> --state out/run-xxx/state_ab.json
                                                   # plain-restart 门：牺牲节点跑 stop→start，
                                                   # 追踪 helper 中毒缺陷（跑完自动删节点）
```

产物在 `out/run-<ts>/`：`state_ab.json` / `state_c.json`（机器可读全量记录）、
`out/full-run-<ts>.log`（控制台日志）。

## 管线（A+B+C）

- **A+B（建+启+四参数）**：模板建节点 → `PUT properties`（**合并模板基线**——整替换语义）
  → 启动 → 容器级观察（`docker inspect/exec` 只读）→ 四参数功能检查
  （env 注入 / extra_hosts 解析 / extra_configs 文件落地 / extra_volumes 写穿）→ 模板服务探针
- **C（关开环）**：全停 → 关项目 → 开项目 → 全启 → 启动分类（409 helper=E / 404=F）
  → 持久化检查（marker / config / env 跨重建存活）

## 编码在脚本里的契约知识（12-07/12-08 踩坑换来的）

1. 节点级 `PUT {"properties":{...}}` 是**整属性替换**，不并模板值 → `merged()` 必合并基线
2. `extra_hosts` 多条目分隔符 = **换行**（逗号是 host:ip 内部分隔符）
3. 改 environment/extra_volumes/extra_configs 必须先停机（否则 409 recreate）
4. 容器名 = `GNS3.<节点名>.<项目uuid>`；`docker inspect/exec` 仅作只读观察
5. 节点生命周期只走 GNS3 API（禁 docker CLI restart）；GNS3 状态可滞后容器 → 以 docker State 为准
6. 建节点走 `POST /v3/projects/{pid}/templates/{tid}`（3.1 新 schema：模板字段顶层拍平，
   `POST /nodes` 传 template_id 已 422）

## 改动时改哪里

- 加模板探针 → `REGISTRY` 加一条（探针命令列表 + 预期正则 + hard/soft）
- 缺陷翻面 → 改 `BASELINE`（模板名单、签名正则、phase）
- 新测试载荷 → 顶部 `TEST_ENV/TEST_HOST/TEST_EV/TEST_CFG`

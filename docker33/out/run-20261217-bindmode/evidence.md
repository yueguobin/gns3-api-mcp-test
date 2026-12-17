# 12-17 ro/rw 探针轮证据（server 3.1.0.dev9+8118fdaac）

两项目：bindmode-ro-rw=75d73b04（v1，语法外探针）/ bindmode-ro-v2=89cac7e6（v2，合语法）。
均 MCP-only + docker inspect 只读 + 宿主侧取证；两项目已 discarded、节点已删、宿主测试目录已清。

## A. 设计语法契约（OpenAPI schema 字段 description 原文）

访问姿势：`POST /v3/access/users/login`（OAuth2 表单 username=admin&password=admin&grant_type=password）→ Bearer `GET /openapi.json`。

- `Docker.extra_volumes` / `DockerPropertiesV8.extra_volumes`:
  "Additional directories to make persistent that are not included in the images VOLUME directive.
   **An entry of the form host:container[:ro] with both paths absolute binds a host path into the container**"
- `DockerSettings.allow_host_binds`:
  "Allow extra_volumes entries of the form host:container[:ro] to bind host paths into Docker containers"
- `DockerSettings.host_bind_roots`:
  "When allow_host_binds is enabled, restrict host bind sources to these directories (empty means any host path may be bound);
   semicolon-separated in the configuration file"
- gns3_server.conf `[Docker]`：`allow_host_binds = True`、`host_bind_roots =`（空）

## B. v1 语法外输入行为学（bindmode-ro-rw，Alpine×3）

B1. 相对路径+后缀 `/labvol:ro`、`/labvol:rw`（容器 5000/5001/5002）——docker inspect Mounts：

    AlpineLinux-1 ["/labvol"]:    Dst=/labvol   Src=<node_dir>/labvol      RW=true   ← 基线（GNS3 管理卷，正常）
    AlpineLinux-2 ["/labvol:ro"]: Dst=/labvol:ro Src=<node_dir>/labvol:ro  RW=true   ← 整串当路径，宿主建出带冒号目录
    AlpineLinux-3 ["/labvol:rw"]: Dst=/labvol:rw Src=<node_dir>/labvol:rw  RW=true

    node2 宿主目录：drwxr-xr-x labvol:ro（ls -la 实录）；容器 env GNS3_VOLUMES=/etc/network:/labvol:ro

B2. 三段式 abs `:rw` `/tmp/gns3-bindmode/host-src:/bindrw:rw`（node3，start 成功）——Mounts 仍字面路径：

    Dst=/tmp/gns3-bindmode/host-src:/bindrw:rw Src=<node_dir>/tmp/gns3-bindmode/host-src:/bindrw:rw RW=true

B3. `volumes` 属性（独立 host-bind 参数假说）：节点 PUT {"properties":{...,"volumes":["/tmp/...:/bindro:ro"]}}
    → 200 静默丢弃（响应不回显、container_id 不变）——dev9 节点/模板 schema 均无此字段。

B4. **ownership helper 409（两段式相对+后缀专属）**：

    单变量隔离（node2）：
      extra_volumes=["/tmp/gns3-bindmode/host-ro:/bindro:ro"]   → start 成功（当时未查 Mounts=证据链断裂点）
      extra_volumes=["/labvol:ro"]                              → start 409（2/2 复现，含双条目组合形态）
    报错原文（两次逐字一致）：
      Ownership helper for 'AlpineLinux-2' failed (exit 125):
      docker: Error response from daemon: invalid mode: /hostvol

    ——/hostvol=EVE-NG 遗留串（12-08 缺陷 D 曾在 perms 路径清剿），helper 路径仍有残留；时序敏感=首启能过、停后再启必炸。
    佐证：/tmp/gns3-bindmode/host-ro 在 v1 曾被 docker create 自动建出=abs 源被正确解析的旁证（v2 已证）。

B5. rw 基线功能（node1 ["/labvol"]）：

    容器→宿主：console `echo from-container > /labvol/ct.txt` → file API 读回 "from-container"
    宿主→容器：node_file_write labvol/from-host.txt "written-from-host" → console `cat` 读回 "written-from-host"
    容器内 mount：/dev/mapper/system-home on /labvol type xfs (rw,...)

## C. v2 合语法全链（bindmode-ro-v2，Alpine×1，双卷对照）

节点 PUT extra_volumes=["/tmp/gns3-bindmode2/host-ro:/bindro:ro", "/tmp/gns3-bindmode2/host-rw:/bindrw"] → 200 落位。

C1. Mounts（首启，docker inspect）：

    [Dst=/bindro Src=/tmp/gns3-bindmode2/host-ro RW=false Mode=]
    [Dst=/bindrw Src=/tmp/gns3-bindmode2/host-rw RW=true  Mode=]
    宿主源目录自动创建：ls /tmp/gns3-bindmode2/ → host-ro、host-rw（12月17 17:33）

C2. 容器侧写探针（console）：

    / # echo from-container > /bindrw/ct.txt          → 成功
    / # echo from-container > /bindro/ct-ro.txt
    /bin/sh: can't create /bindro/ct-ro.txt: Read-only file system   ← 内核级拒写
    / # ls -l /bindro/ /bindrw/
    /bindro/: total 0
    /bindrw/: total 4  -rw-r--r-- root root 15 ct.txt

C3. 宿主侧写穿：

    host-rw 落盘验证：cat /tmp/gns3-bindmode2/host-rw/ct.txt → "from-container"
    宿主写 ro 源：echo written-from-host > /tmp/gns3-bindmode2/host-ro/from-host.txt
    容器读回：console `cat /bindro/from-host.txt` → "written-from-host"   ← ro=宿主→容器单向喂

C4. stop→start（re-establish 路径，v1 炸 helper 的场景）：

    start 200；Mounts 复验 [bindro RW=false Src=/tmp/gns3-bindmode2/host-ro][bindrw RW=true]
    cat /tmp/gns3-bindmode2/host-rw/ct.txt → "from-container"（数据存活）

## D. 结论

- rw、ro 均为设计内能力：`host:container[:ro]` 两段绝对路径，无 `:rw` 写法（rw=隐式默认）。
- 语法外输入（相对路径、`:rw` 假后缀）→ 整串落字面路径分支（GNS3 管理卷语义），属正常分支行为非缺陷。
- 健壮性尾巴：两段式相对+后缀串使 ownership helper 在 re-establish 时炸 `invalid mode: /hostvol`（EVE-NG 遗留串复活实锤，仅语法外输入可触发）。
- 方法论教训：探参数语法先查 server 自吐 /openapi.json；start 成功≠挂载正确（必须 inspect Mounts）。

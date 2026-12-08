# docker33 复测轮记录

| 轮次 | 被测 | 结果摘要 | 留证 |
|---|---|---|---|
| 12-08 glibc 轮 (run-103553/104113) | 67dde9ae5 + glibc busybox + init.sh su-fallback | AB 30/33（PGPP FIXED(C)；AAA FAIL-KNOWN(C)）；C 27 FIXED(E) + NFS/AAA/StoneWork 409；plain-restart 对 ev 节点 100% 毒且粘性 | out/run-20261208-103553、run-20261208-104113 |
| 12-08 musl 轮 (run-110742/110921/111325) | 67dde9ae5 + **musl busybox v1.38.0 static-pie**（进程 11:04 重启） | **AB 31/33、C 29/33**；AAA 全翻面；Fatal glibc 0/0；D 属主原生；E 唯一残留=NFS | 见下 |

## musl 轮定案（12-08）

- **缺陷 C 定案全修**：PGPP FIXED(C)；**AAA 全翻面 FIXED(TPL)**——机制：容器 `Tty=true + OpenStdin=true`，`starter.sh → exec bash -i` 永等 stdin 无 EOF = 常驻，musl su 链完整送达 Cmd；上轮"AAA 模板层 exit-0"定性作废。日志 `Fatal glibc` 计数 0/0。
- **AB 31/33**：28 PASS + PGPP + AAA；StoneWork 维持 FAIL-KNOWN(TPL)（模板 `/root/stonework-gns3-startup.sh` 缺失，127）；OpenLDAP slapd miss = 并发下全新 bootstrap >75s 的探针假阳（活体 slapd UP，3890/6360 监听），settle 已调 120。
- **C 29/33**：27 FIXED(E) + AAA + OpenLDAP；IOL×2 persist 假阴已修（no_shell 镜像走宿主侧验证：ADVTEST_ENV 在 Config.Env、advfile33.txt 落地 configs/）。
- **缺陷 D 确认修复**：perms 全真路径零 /hostvol，属主=镜像原生（freeradius 101:101、tacacs 0:0、network 1000:1000）。注释噪音源头仍在（SKIP_INIT 的 perms 带 `# gns3:` 注释行），INIT 容器本轮 0 例报错，非致命。
- **缺陷 E 唯一残留 = NFS-ImageServer**：模板基线 ev = 宿主绝对路径 `/home/yueguobin/GNS3/images`（镜像目录空壳仅 .gns3_perms）；干净 stop → 关项目 → 开项目 → start 409 `helper … failed (exit 1): `（stderr 空串）；跨两轮构建 3/3 确定性复现；真 images 目录属主 1000:1000 未动。IOL（SKIP_INIT 不经 helper）带 ev plain-restart 200 = 免疫佐证。
- **Phase D 门**：Alpine params plain-restart 409 = E2 未修（预期）；纯模板 200。

## 留证项目（GNS3 服务器上）

- `matrix33-111325 = 226a97f6`：NFS-ImageServer（409 毒证，stopped/created）+ OpenLDAP + Cisco IOL-XE/L2 活体对照
- `matrix33-110742 = ad2ff34d`：PGPP + AAA 活体（Fatal=0 证据）
- 全量轮项目 matrix33-110921 = 400ca658 已自动清理

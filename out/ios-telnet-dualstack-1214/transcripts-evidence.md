# 回显形态原始数据（12-14 轮 device_config_send transcript 逐字摘录）

## 形态 A：dynamips/IOSv 提示符行截断碎片（间歇性）

### 实例 1：R2 首推（环形配置批次）transcript 结尾
```
R2(config-if)#ipv6 ospf 1 area 0
R2(config-if)#no shutdown
R2(
R2(config-if)#end
R2#
```
`R2(` = 完整提示符 `R2(config-if)#` 只回来了 3 字符+换行。

### 实例 2：R5 重推（修正版全量配置）
- banner 后：`...End with CNTL/Z.\nR5(\nR5(config)#\nR5(config)#hostname R5`
- Gi0/2 块尾：`R5(config-if)#no shutdown\nR5(conf\nR5(config-if)#`

### 实例 3：write memory 批次
- R2：`R2(config)#write memory\n             ^\n% Invalid input detected at '^' marker.\n\nR2(conf\nR2(config)#end`
- R5：`R5(config)#\nR5(confi\nR5(config)#\nR5(config)#end`

### 复现实验（当晚，`["end","write memory"]`）：
R2 结果**干净无碎片**：
```
configure terminal
Enter configuration commands, one per line.  End with CNTL/Z.
R2(config)#end
R2#write memory
Building configuration...
[OK]
R2#
```
→ 间歇性（设备回显跨 runner 读窗边界时才发生），未复现。回读验证配置全部实际落位（R2 接口 up/up 带正确 IP），纯 transcript 展示层 cosmetic。

## 形态 B：IOU/docker-IOL 提示符双份（系统性）

### 实例：R3 修正推送（逐字）
```
R3(config)#
R3(config)#
R3(config)#interface Ethernet0/0
R3(config-if)#
R3(config-if)#ip address 10.0.23.1 255.255.255.252
R3(config-if)#
R3(config-if)#
```

### 对照：R1(dynamips) 同一命令流干净回显
```
configure terminal
Enter configuration commands, one per line.  End with CNTL/Z.
R1(config)#hostname R1
R1(config)#no ip domain lookup
R1(config)#ipv6 unicast-routing
```

### 复现实验（当晚，SW1 `["end","write memory"]`）：
**稳定复现**：
```
SW1(config)#
SW1(config)#
SW1(config)#end
SW1#
SW1#write memory
...
```
→ 定性（用户指正）：netmiko 执行时默认补发回车，每多一个回车设备多回一个提示符，IOL/IOU 通道的补发回车以独立提示符行回显——**正常发送行为，非问题**。

## 关联证据：SW2 e0/1（→PC1 方向）计数器与日志
- 首发故障期：output 960 包 / **311 output errors + 311 collisions**、reliability 180/255、输入广播终生 1 个
- 抓包（pcap/sw2-pc1.pcap）：仅 PC1 出向 ARP×3，零回程帧；pcap/sw1-sw2.pcap 中 R3 echo 正常穿越 SW1→SW2
- 修复后复发：`*Dec 14 13:40:16.215: %AMDP2_FE-6-EXCESSCOLL: Ethernet0/1 TDR=0, TRC=0`（重启+换链后）
- 同期 PC1 直连 R3 同地址同配置 v4/v6 全绿（见 report.md 修正版 bisect 表）

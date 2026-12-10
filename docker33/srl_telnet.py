#!/usr/bin/env python3
"""SR Linux telnet 设备类型（netmiko NokiaSrosTelnet 的最小子类）。

【12-10 定案】SRLinux docker_exec console（gns3server `_LazyExecTelnetServer`：
TCP telnet 语义、exec 首连接拉起、全客户端广播共享、CLI 退出后下轮重建）+
netmiko **nokia_sros_telnet** 基类直连可用（SRL 共享 `A:...#` 提示符形态）。

唯一要改的点：BaseConnection.telnet_login 默认 `pri_prompt_terminator=r"#\\s*$"`
是**行尾锚定**正则，而 sr_cli 的 prompt 尾巴永远跟着 ANSI 转义
（`A:root@srlinux#\\x1b[15D...`）→ `#` 永不在行尾 → 20 轮耗尽 → Netmiko
AuthenticationException("Login failed")。首轮 srl_cli_test 540s×36 连全败的真因
（此前在他人节点上偶通 = TCP 分块运气，某块恰切在 # 后）。

修法 = 终结符放宽为 `#[^\\n]*$`（同行 ANSI 由 [^\\n]* 吃掉，re.M 下 $ 匹配行尾），
其余（session_preparation 的 SR OS environment 命令在 sr_cli 上报 Unknown token、
无害噪音；set_base_prompt/strip 对双行 prompt 的处理）全继承 NokiaSrosTelnet。

注册为 netmiko device_type "gns3_srl_telnet"（幂等）。
"""
import importlib

from netmiko.nokia.nokia_sros import NokiaSrosTelnet

# `#` 后允许同行任意非换行物（ANSI 转义），到行尾即认
SRL_PRI_TERMINATOR = r"#[^\n]*$"
SRL_ALT_TERMINATOR = r">[^\n]*$"


class SRLTelnetConnection(NokiaSrosTelnet):
    def telnet_login(self, pri_prompt_terminator: str | None = None,
                     alt_prompt_terminator: str = SRL_ALT_TERMINATOR, **kwargs) -> str:
        return super().telnet_login(
            pri_prompt_terminator=pri_prompt_terminator or SRL_PRI_TERMINATOR,
            alt_prompt_terminator=alt_prompt_terminator,
            **kwargs,
        )


_registered = False

def register_custom_device_type() -> None:
    global _registered
    if _registered:
        return
    sd = importlib.import_module("netmiko.ssh_dispatcher")
    sd.CLASS_MAPPER_BASE["gns3_srl_telnet"] = SRLTelnetConnection
    sd.CLASS_MAPPER["gns3_srl_telnet"] = SRLTelnetConnection
    sd.platforms = sorted(sd.CLASS_MAPPER.keys())
    sd.platforms_base = sorted(sd.CLASS_MAPPER_BASE.keys())
    sd.telnet_platforms = [x for x in sd.platforms if "telnet" in x]
    _registered = True


register_custom_device_type()

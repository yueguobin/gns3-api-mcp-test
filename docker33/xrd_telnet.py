#!/usr/bin/env python3
"""XRd telnet 连接类：回车探测登录（仿 gns3-server custom_netmiko/vpcs_telnet.py）。

【12-10 用户纠正：历史实验件，正式口径禁用】此类的使用前提是节点 console_type
被手术成 telnet——而 XRd 模板必须保持原生 docker_exec（改 telnet 容器起不来）。
正式口径 = 模板原样 + netmiko cisco_xr_telnet 直连 console 端口（docker_exec
console 同样以 TCP telnet 语义服务，每连接新会话）。保留本文件仅为记录调查过程。


console 语义（12-10 单元 1 实测定案）：telnet console 是"不喂不出"的直播流——
不敲回车 tty 无任何输出；banner 印完即入历史，晚连接者一无所见。
netmiko 标准 telnet_login 静等 Username: 模式 → 静默 console 上必死。
解法 = vpcs_telnet 同款：写 b"\\n" ×4（隔 0.5s）戳醒 tty，按响应分支：
  - 响应含 Username: → 正常登录（admin/cisco）
  - 响应含 XR 提示符  → 直通（已登录态）
注册为 netmiko device_type "gns3_xrd_telnet"（仿 ruijie_telnet.register_custom_device_type）。
"""
import re
import time
import logging

from netmiko.cisco.cisco_xr import CiscoXrTelnet as CiscoXRTelnetConnection

logger = logging.getLogger(__name__)

XR_PROMPT = r"(?:RP/0/[^\n]*#\s*$|\(config\)#\s*$)"
USERNAME_PAT = r"Username:\s*$"
PASSWORD_PAT = r"assword:\s*$"


class XRDTelnetConnection(CiscoXRTelnetConnection):
    def telnet_login(
        self,
        pri_prompt_terminator: str | None = None,
        alt_prompt_terminator: str = r"",
        username_pattern: str = USERNAME_PAT,
        pwd_pattern: str = PASSWORD_PAT,
        delay_factor: float = 1.0,
        max_loops: int = 20,
    ) -> str:
        """回车探测登录：\\n ×4/轮，最多 3 轮；按 tty 响应分支登录或直通。"""
        delay_factor = self.select_delay_factor(delay_factor)
        return_msg = ""

        try:
            initial = self.read_channel()
            if initial:
                return_msg += initial
        except Exception:
            pass

        for round_no in range(3):
            # 回车探测：4× (write \n; sleep 0.5; read)
            for _ in range(4):
                try:
                    self.remote_conn.write(b"\n")
                    time.sleep(0.5 * delay_factor)
                    new = self.read_channel()
                    if new:
                        return_msg += new
                except Exception as e:
                    logger.debug("enter-probe write/read error: %s", e)

            if re.search(username_pattern, return_msg, flags=re.M):
                # 登录分支
                self.remote_conn.write(b"admin\n")
                out = self.read_until_pattern(pattern=pwd_pattern, read_timeout=20)
                return_msg += out
                self.remote_conn.write(b"cisco\n")
                out = self.read_until_pattern(pattern=pri_prompt_terminator or XR_PROMPT, read_timeout=30)
                return_msg += out
                if re.search(pri_prompt_terminator or XR_PROMPT, return_msg, flags=re.M):
                    logger.info("XRd login via enter-probe succeeded")
                    return return_msg
                return_msg += "\n(login attempt failed, re-probing)\n"

            if re.search(pri_prompt_terminator or XR_PROMPT, return_msg, flags=re.M):
                logger.info("XRd direct prompt (no login required)")
                return return_msg

        # 兜底：最后再等一次提示符
        out = self.read_until_pattern(pattern=pri_prompt_terminator or XR_PROMPT, read_timeout=15)
        return_msg += out
        if re.search(pri_prompt_terminator or XR_PROMPT, return_msg, flags=re.M):
            return return_msg
        raise Exception(f"XRd enter-probe login failed; console output tail: {return_msg[-200:]!r}")


_registered = False

def register_custom_device_type() -> None:
    """注册 device_type "gns3_xrd_telnet"（幂等）。"""
    global _registered
    if _registered:
        return
    import importlib
    sd = importlib.import_module("netmiko.ssh_dispatcher")
    sd.CLASS_MAPPER_BASE["gns3_xrd_telnet"] = XRDTelnetConnection
    sd.CLASS_MAPPER["gns3_xrd_telnet"] = XRDTelnetConnection
    sd.platforms = sorted(sd.CLASS_MAPPER.keys())
    sd.platforms_base = sorted(sd.CLASS_MAPPER_BASE.keys())
    sd.telnet_platforms = [x for x in sd.platforms if "telnet" in x]
    _registered = True


register_custom_device_type()

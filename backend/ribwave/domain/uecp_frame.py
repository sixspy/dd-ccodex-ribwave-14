"""UECP 帧外壳。

起始 0xFE，停止 0xFF。中间若出现 0xFE、0xFF 或转义符 0xFD，
要写成 0xFD 再跟原字节异或 0x20 的那一字节。
校验覆盖地址、序号、长度和报文，不含起始和停止。

这一版台子接两种元素：
- 节目识别元素（MEC 0x01，数据两字节）折成一组 0A；
- 发射功率控制元素（MEC 0x1E，数据六字节）：前四字节是台址 ASCII，
  后两字节是幅值位段大端读数（瓦）。它只驱动功率针和禁播闸门，
  本身不是播出内容，永远不折 RDS 分组、永远不进正式播出册。
其它元素保留帧头供预览，不假装解出了没有实现的报文体。
"""

from __future__ import annotations

from ribwave.domain.crc16 import UecpCrc16

STA = 0xFE
STP = 0xFF
ESC = 0xFD
MEC_PI = 0x01
MEC_POWER = 0x1E
POWER_SITE_LEN = 4
POWER_AMP_LEN = 2
POWER_DATA_LEN = POWER_SITE_LEN + POWER_AMP_LEN
STUFFED = {STA, STP, ESC}


class UecpError(Exception):
    def __init__(self, code: str, text: str, extra: dict | None = None) -> None:
        super().__init__(text)
        self.code = code
        self.text = text
        self.extra = extra or {}


def stuff(payload: bytes) -> bytes:
    out = bytearray()
    for byte in payload:
        if byte in STUFFED:
            out.append(ESC)
            out.append(byte ^ 0x20)
        else:
            out.append(byte)
    return bytes(out)


def unstuff(payload: bytes) -> bytes:
    out = bytearray()
    index = 0
    while index < len(payload):
        byte = payload[index]
        if byte == ESC:
            if index + 1 >= len(payload):
                raise UecpError("UECP_STUFF", "转义字节后面断了")
            out.append(payload[index + 1] ^ 0x20)
            index += 2
            continue
        out.append(byte)
        index += 1
    return bytes(out)


def build_frame(addr: int, sqc: int, mec: int, dsn: int, psn: int, data: bytes) -> bytes:
    message = bytes((mec & 0xFF, dsn & 0xFF, psn & 0xFF)) + data
    if len(message) > 255:
        raise UecpError("UECP_LEN", "报文长过一字节能写的长度")
    head = bytes(((addr >> 8) & 0xFF, addr & 0xFF, sqc & 0xFF, len(message))) + message
    crc = UecpCrc16().compute(head)
    body = head + bytes(((crc >> 8) & 0xFF, crc & 0xFF))
    return bytes((STA,)) + stuff(body) + bytes((STP,))


def build_power_frame(addr: int, sqc: int, site_code: str, amplitude_w: int) -> bytes:
    """造一帧发射功率控制元素（MEC 0x1E），供台面压测和回归使用。"""

    site = (site_code or "").strip().upper().encode("ascii", errors="replace")[:POWER_SITE_LEN]
    site = site.ljust(POWER_SITE_LEN, b"?")
    watts = int(amplitude_w)
    if not 0 <= watts <= 0xFFFF:
        raise UecpError("UECP_POWER", "功率幅值位段只收 0..65535 瓦")
    data = site + bytes(((watts >> 8) & 0xFF, watts & 0xFF))
    return build_frame(addr, sqc, MEC_POWER, 0, 0, data)


def _take_frame(raw: bytes) -> bytes:
    if not raw or raw[0] != STA:
        raise UecpError("UECP_STA", "UECP 帧不是从起始标记开始")
    out = bytearray((STA,))
    index = 1
    while index < len(raw):
        byte = raw[index]
        if byte == ESC:
            if index + 1 >= len(raw):
                raise UecpError("UECP_STUFF", "转义字节后面断了")
            out.append(ESC)
            out.append(raw[index + 1])
            index += 2
            continue
        out.append(byte)
        index += 1
        if byte == STP:
            return bytes(out)
    raise UecpError("UECP_STP", "UECP 帧没有停止标记")


def parse_frame(raw: bytes) -> dict:
    framed = _take_frame(raw)
    try:
        plain = bytes((framed[0],)) + unstuff(framed[1:-1]) + bytes((framed[-1],))
    except UecpError:
        raise
    if len(plain) < 9 or plain[0] != STA or plain[-1] != STP:
        raise UecpError("UECP_LEN", "UECP 帧太短")
    addr = (plain[1] << 8) | plain[2]
    sqc = plain[3]
    mfl = plain[4]
    end = 5 + mfl
    if end + 2 >= len(plain):
        raise UecpError("UECP_LEN", "报文长度和帧对不上", {"addr": addr, "sqc": sqc, "mfl": mfl})
    message = plain[5:end]
    claimed = (plain[end] << 8) | plain[end + 1]
    if plain[end + 2] != STP or end + 3 != len(plain):
        raise UecpError("UECP_STP", "停止标记没有贴在校验后面")
    covered = plain[1:end]
    ok = UecpCrc16().matches(covered, claimed)
    view = {
        "addr": addr,
        "sqc": sqc,
        "mfl": mfl,
        "mec": message[0] if message else None,
        "dsn": message[1] if len(message) > 1 else None,
        "psn": message[2] if len(message) > 2 else None,
        "data_hex": message[3:].hex().upper() if len(message) > 3 else "",
        "crc_ok": ok,
    }
    if not ok:
        raise UecpError("UECP_CRC", "UECP 帧校验对不上", {"uecp": view})
    if len(message) < 3:
        raise UecpError("UECP_MEC", "报文还没写到数据集和节目号", {"uecp": view})
    if message[0] == MEC_PI:
        view["mec_name"] = "节目识别"
        data = message[3:]
        if len(data) != 2:
            raise UecpError("UECP_MEC", "节目识别元素要正好两字节", {"uecp": view})
        view["pi"] = (data[0] << 8) | data[1]
    elif message[0] == MEC_POWER:
        view["mec_name"] = "功率控制"
        data = message[3:]
        if len(data) != POWER_DATA_LEN:
            raise UecpError("UECP_MEC", "功率控制元素要台址四字节加幅值两字节", {"uecp": view})
        view["site_code"] = bytes(data[0:POWER_SITE_LEN]).decode("ascii", errors="replace").rstrip("?").strip()
        view["power_w"] = (data[POWER_SITE_LEN] << 8) | data[POWER_SITE_LEN + 1]
    else:
        view["mec_name"] = "未接入元素"
    return view

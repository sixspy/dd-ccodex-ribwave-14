"""分组预览。只读目录和功率针，不写带轴。

可播要同时满足：报文能拆成四块、校验和组型对得上、节目识别在目录里、
交替频率没有越界、节目名或文本落在基本集里、针位没有高过执照功率。
"""

from __future__ import annotations

from ribwave.config import Settings
from ribwave.domain.group_codec import CodecError, GroupCodec, normalize_hex
from ribwave.domain.models import Reason
from ribwave.domain.uecp_frame import MEC_POWER
from ribwave.repos.base import DeskConnection
from ribwave.repos.pi_repo import PiRepo
from ribwave.repos.power_repo import PowerRepo
from ribwave.usecases.power_gate import PowerGate

CRC_LABEL = {
    "computed": "作曲台现算",
    "attached": "报文自带",
}


class PreviewGroup:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.codec = GroupCodec()
        self.programs = PiRepo()
        self.power = PowerRepo()

    def run(self, con: DeskConnection, hex_body: str) -> dict:
        normalized = normalize_hex(hex_body)
        try:
            power_view = self.codec.sniff_power_frame(hex_body)
        except CodecError as exc:
            extra = exc.extra or {}
            return _blank(
                [Reason(exc.code, exc.text)],
                normalized=str(extra.get("normalized") or normalized),
                uecp=extra.get("uecp"),
            )
        if power_view is not None:
            return self._preview_power(con, power_view, normalized)
        try:
            group = self.codec.parse(hex_body)
        except CodecError as exc:
            extra = exc.extra or {}
            return _blank(
                [Reason(exc.code, exc.text)],
                normalized=str(extra.get("normalized") or normalized),
                uecp=extra.get("uecp"),
            )
        reading = self.codec.interpret(group)
        reasons = list(reading["reasons"])
        program = None if group.pi == 0 else self.programs.get(con, group.pi_hex)
        needle_view = None
        if group.pi != 0 and program is None:
            reasons.append(Reason("PI_UNKNOWN", f"节目识别 {group.pi_hex} 还没进目录"))
        if program is not None:
            needle = self.power.latest_for_site(con, str(program["site_code"]))
            licensed = int(program["licensed_erp_w"])
            if needle is not None:
                needle_view = {
                    "site_code": needle.site_code,
                    "site_name": needle.site_name,
                    "needle_w": needle.needle_w,
                    "licensed_w": licensed,
                    "alarm": needle.alarm,
                    "ratio": round(needle.needle_w / licensed, 3) if licensed else 0,
                }
                if needle.needle_w > licensed:
                    reasons.append(
                        Reason(
                            "POWER_OVER",
                            f"{needle.site_name}针位 {needle.needle_w} 瓦，高过执照 {licensed} 瓦",
                        )
                    )
        method = str(program["af_method"]) if program else ""
        af_rows = list(reading["af"])
        if method == "B":
            af_rows = [item for item in af_rows if item.get("kind") != "header"]
        payload = _blank(reasons, normalized=normalized, uecp=group.uecp, parsed=True)
        payload.update(
            {
                "airable": not reasons,
                "crc_mode": group.crc_mode,
                "crc_label": CRC_LABEL.get(group.crc_mode, group.crc_mode),
                "pi_hex": group.pi_hex,
                "pi": group.pi,
                "call_name": "" if program is None else str(program["call_name"]),
                "coverage": "" if program is None else str(program["coverage"]),
                "site_code": "" if program is None else str(program["site_code"]),
                "af_method": method,
                "group_code": group.group_code,
                "group_type": group.group_type,
                "version": group.version,
                "pty": group.pty,
                "pty_name": reading["pty_name"],
                "tp": group.tp,
                "ta": reading["ta"],
                "music": reading["music"],
                "di": reading["di"],
                "blocks": [item.as_dict() for item in group.reports],
                "af": af_rows,
                "ps_address": reading["ps_address"],
                "ps_pair": reading["ps_pair"],
                "radiotext": reading["radiotext"],
                "clock": reading["clock"],
            }
        )
        payload["power"] = needle_view
        payload["reasons"] = [reason.as_dict() for reason in reasons]
        return payload

    def _preview_power(self, con: DeskConnection, view: dict, normalized: str) -> dict:
        """功率控制帧的只读预判：只看执照底数，不落针、不解锁、不写任何账。"""

        site = str(view.get("site_code") or "").upper()
        watts = int(view.get("power_w") or 0)
        reasons: list[Reason] = []
        site_row = self.power.site_row(con, site)
        licensed = self.programs.license_for_site(con, site)
        site_name = str(site_row["site_name"]) if site_row else ""
        if site_row is None or licensed is None:
            reasons.append(Reason("POWER_SITE_UNKNOWN", f"功率帧台址 {site or '空白'} 不在发射台台账里"))
            over = False
        else:
            over = watts > int(licensed)
            if over:
                reasons.append(
                    Reason(
                        "POWER_OVER",
                        f"功率硬熔断：{site_name}（{site}）幅值 {watts} 瓦冲破执照 {int(licensed)} 瓦，本帧丢弃不入册",
                    )
                )
        if not over and not reasons and PowerGate.is_blocked(site):
            reasons.append(
                Reason("POWER_BLOCKED", f"{site} 台址仍在越阈粘滞禁播中，本合规帧核准后才解除")
            )
        payload = _blank(reasons, normalized=normalized, uecp=view)
        payload["power_frame"] = {
            "site_code": site,
            "site_name": site_name,
            "power_w": watts,
            "licensed_w": licensed,
            "over": over,
            "blocked": PowerGate.is_blocked(site),
            "mec": MEC_POWER,
        }
        payload["power"] = {
            "site_code": site,
            "site_name": site_name,
            "needle_w": watts,
            "licensed_w": licensed or 0,
            "alarm": "超执照" if over else "平稳",
            "ratio": round(watts / licensed, 3) if licensed else 0,
        }
        return payload


def _blank(reasons: list[Reason], normalized: str = "", uecp: dict | None = None, parsed: bool = False) -> dict:
    return {
        "parsed": parsed,
        "airable": False,
        "reasons": [reason.as_dict() for reason in reasons],
        "normalized": normalized,
        "crc_mode": "",
        "crc_label": "",
        "pi_hex": "",
        "pi": None,
        "call_name": "",
        "coverage": "",
        "site_code": "",
        "af_method": "",
        "group_code": "",
        "group_type": None,
        "version": "",
        "pty": None,
        "pty_name": "",
        "tp": None,
        "ta": None,
        "music": None,
        "di": None,
        "blocks": [],
        "af": [],
        "ps_address": None,
        "ps_pair": "",
        "radiotext": None,
        "clock": None,
        "uecp": uecp,
        "power": None,
        "power_frame": None,
    }

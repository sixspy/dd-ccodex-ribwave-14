"""推进一条带轴。预览可播就写播出槽，否则写废组堆。两条路用同一笔连接提交。

UECP 功率控制帧不走这套账：合规的只落功率针（带轴记一笔「计量」，不进播出槽），
越限的由 PowerGate 在入口硬熔断，本帧连同整笔事务一起丢弃，正式播出册零净增。
"""

from __future__ import annotations

from ribwave.config import Settings, isoformat, utc_now
from ribwave.domain.group_codec import CodecError, GroupCodec, normalize_hex
from ribwave.repos.air_repo import AirRepo
from ribwave.repos.base import DeskConnection
from ribwave.repos.reel_repo import ReelRepo
from ribwave.repos.scrap_repo import ScrapRepo
from ribwave.repos.staff_repo import StaffRepo
from ribwave.usecases.faults import DeskFault
from ribwave.usecases.power_gate import PowerGate
from ribwave.usecases.preview_group import PreviewGroup

LANES = {
    "主值": "主编码",
    "备值": "备编码",
    "夜班": "监听编码",
}


class SubmitReel:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.preview = PreviewGroup(settings)
        self.reels = ReelRepo()
        self.air = AirRepo()
        self.scrap = ScrapRepo()
        self.staff = StaffRepo()
        self.codec = GroupCodec()
        self.gate = PowerGate(settings)

    def push(self, badge: str, reel_no: str, hex_body: str, note: str = "", when: str | None = None) -> dict:
        cleaned_no = (reel_no or "").strip()
        if not cleaned_no:
            raise DeskFault(400, "带号是空的")
        if len(cleaned_no) > 40:
            raise DeskFault(400, "带号太长")
        moment = when or isoformat(utc_now())
        remark = (note or "").strip()[:200]

        try:
            power_view = self.codec.sniff_power_frame(hex_body)
        except CodecError as exc:
            raise DeskFault(422, exc.text) from exc
        if power_view is not None:
            # 硬熔断在独立连接里落红针后抛错；本调用不产生任何带轴/废组/播出行。
            metering = self.gate.register(power_view, when=moment)
            with DeskConnection(self.settings.db_path) as con:
                reel = self.reels.insert(
                    con,
                    reel_no=cleaned_no,
                    hex_body=normalize_hex(hex_body),
                    note=remark,
                    badge=badge,
                    received_at=moment,
                    verdict="metered",
                    pi_hex="",
                    group_label="功率控制帧",
                    ps_text=f"{metering['site_code']} 幅值 {power_view['power_w']} 瓦（合规计量）",
                )
            return {
                "reel": reel,
                "on_air": None,
                "scrap": None,
                "preview": self._power_preview(power_view, metering, blocked=False),
                "power_frame": True,
            }

        with DeskConnection(self.settings.db_path) as con:
            view = self.preview.run(con, hex_body)
            site = str(view.get("site_code") or "").upper()
            self.gate.assert_air_allowed(site)
            person = self.staff.get_by_badge(con, badge)
            lane = LANES.get(str(person["desk"]), "未排班") if person else "未排班"
            segment_addr, segment_text = _segment(view)
            verdict = "aired" if view["airable"] else "scrapped"
            reel = self.reels.insert(
                con,
                reel_no=cleaned_no,
                hex_body=str(view.get("normalized") or ""),
                note=remark,
                badge=badge,
                received_at=moment,
                verdict=verdict,
                pi_hex=str(view.get("pi_hex") or ""),
                group_label=str(view.get("group_code") or ""),
                ps_text=segment_text,
            )
            aired = None
            piled = None
            if view["airable"]:
                slot = self.air.place(
                    con,
                    {
                        "reel_id": reel["id"],
                        "pi_hex": view["pi_hex"],
                        "group_code": view["group_code"],
                        "group_type": int(view["group_type"]),
                        "version": view["version"],
                        "pty": int(view["pty"]),
                        "pty_name": view["pty_name"],
                        "tp": int(view["tp"] or 0),
                        "ta": -1 if view["ta"] is None else int(view["ta"]),
                        "music": -1 if view["music"] is None else int(view["music"]),
                        "segment_addr": segment_addr,
                        "segment_text": segment_text,
                        "af_codes": ",".join(str(item["code"]) for item in view["af"]),
                        "af_text": " / ".join(str(item["label"]) for item in view["af"]),
                        "encoder_lane": lane,
                        "crc_mode": view["crc_mode"],
                        "aired_at": moment,
                    },
                )
                aired = slot.as_dict()
            else:
                reasons = view["reasons"] or [{"code": "REJECT", "text": "不能进槽"}]
                ticket = self.scrap.pile(
                    con,
                    reel_id=int(reel["id"]),
                    reason_code=str(reasons[0]["code"]),
                    reason_text="；".join(str(item["text"]) for item in reasons),
                    pi_hex=str(view.get("pi_hex") or ""),
                    hex_body=str(view.get("normalized") or ""),
                    piled_at=moment,
                )
                piled = ticket.as_dict()
                piled["reel_no"] = cleaned_no
        return {"reel": reel, "on_air": aired, "scrap": piled, "preview": view, "power_frame": False}

    def _power_preview(self, view: dict, metering: dict, blocked: bool) -> dict:
        site = str(view.get("site_code") or "").upper()
        watts = int(view.get("power_w") or 0)
        return {
            "parsed": True,
            "airable": False,
            "reasons": [],
            "normalized": "",
            "power_frame": {
                "site_code": site,
                "site_name": metering["site_name"],
                "power_w": watts,
                "licensed_w": metering["needle"]["licensed_w"],
                "over": False,
                "blocked": blocked,
            },
        }


def _segment(view: dict) -> tuple[int, str]:
    if view.get("ps_address") is not None and view.get("ps_pair"):
        return int(view["ps_address"]), str(view["ps_pair"])
    radio = view.get("radiotext") or None
    if radio and radio.get("clean") and radio.get("text"):
        return int(radio["address"]), str(radio["text"])
    clock = view.get("clock") or None
    if clock and clock.get("ok") and clock.get("iso"):
        return 0, str(clock["iso"])
    if view.get("ps_pair"):
        return int(view.get("ps_address") or 0), str(view["ps_pair"])
    return 0, ""

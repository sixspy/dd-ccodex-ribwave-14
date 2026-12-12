"""切口 14 母仓种子。甲路径（入口硬熔断）已接线，见 usecases/power_gate.py。"""

CUT_ID = 14
TITLE = "功率越阈禁假绿可播"
SYMPTOM = "功率越阈仍假绿可播"


def wired() -> bool:
    return True

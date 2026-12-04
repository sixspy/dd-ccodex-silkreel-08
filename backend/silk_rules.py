"""缫丝纤度口径、等级带与工艺手册摘录。"""
from __future__ import annotations

from statistics import mean, pstdev
from typing import Iterable

GRADE_ORDER = ("特级", "优等", "合格", "等外")
DENIER_TARGETS = {
    "20/22": (20.0, 22.5),
    "21/23": (21.0, 23.5),
    "22/24": (22.0, 24.5),
    "23/25": (23.0, 25.5),
    "24/26": (24.0, 26.5),
    "26/28": (26.0, 28.5),
    "27/29": (27.0, 29.5),
    "28/30": (28.0, 30.5),
    "29/31": (29.0, 31.5),
    "30/32": (30.0, 32.5),
}

HANDBOOK_EXTRA: list[dict[str, str]] = [
    {
        "title": "煮茧循环",
        "body": "每锅次记录浸透、蒸煮、调整三循环。槽温探针空桩未联机时只许人工录入并标出来源。",
    },
    {
        "title": "筒管落丝",
        "body": "落丝须绑定已收锅场次。毛重、皮重、净重与计长一并落账，禁止只改显示不改库。",
    },
    {
        "title": "抱合切断",
        "body": "抱合力与切断口距同台录入。正式检须先有封存曲线；影子检仅供试车不计发运。",
    },
    {
        "title": "丝绞库位",
        "body": "入库写净重与剩余米数同源。出库扣余须回写丝绞剩余，禁止只改运单。",
    },
    {
        "title": "并发争用",
        "body": "封存曲线与正式抱合检写口互斥。落败工位只记痕迹，不得继续写正式行。",
    },
]


def denier_stats(points: Iterable[float]) -> tuple[float, float]:
    vals = list(points)
    if not vals:
        return 0.0, 0.0
    avg = mean(vals)
    if len(vals) < 2:
        return avg, 0.0
    sd = pstdev(vals)
    cv = (sd / avg * 100.0) if avg else 0.0
    return round(avg, 3), round(cv, 3)


def grade_from_denier(avg_denier: float, cv_pct: float) -> str:
    if avg_denier <= 0:
        return "等外"
    if cv_pct <= 12.0 and 20.5 <= avg_denier <= 22.0:
        return "特级"
    if cv_pct <= 14.5 and 20.0 <= avg_denier <= 23.0:
        return "优等"
    if cv_pct <= 18.0 and 19.5 <= avg_denier <= 24.5:
        return "合格"
    return "等外"


def cohesion_qualified(cohesion_n: float, cut_mm: float, grade: str) -> bool:
    if grade == "等外":
        return False
    floor = {"特级": 28.0, "优等": 26.0, "合格": 24.0}.get(grade, 99.0)
    if cohesion_n < floor:
        return False
    if cut_mm > 0.85:
        return False
    return True


def target_band(label: str) -> tuple[float, float] | None:
    return DENIER_TARGETS.get(label)


def explain_grade(avg_denier: float, cv_pct: float) -> str:
    g = grade_from_denier(avg_denier, cv_pct)
    band = None
    for name, (lo, hi) in DENIER_TARGETS.items():
        if lo <= avg_denier <= hi:
            band = name
            break
    if band:
        return f"档内{band}，定级{g}，均纤{avg_denier}旦，不匀率{cv_pct}%"
    return f"定级{g}，均纤{avg_denier}旦，不匀率{cv_pct}%"


def soak_minutes_for_grade(sort_grade: str, cycle_no: int) -> int:
    base = {"上茧": 42, "次上": 38, "上中": 35, "次中": 32}.get(sort_grade, 30)
    return base + max(0, cycle_no - 1) * 4


def steam_setpoint(sort_grade: str, cycle_no: int) -> float:
    table = {
        "上茧": (96.5, 97.2, 97.8),
        "次上": (96.0, 96.8, 97.4),
        "上中": (95.5, 96.2, 96.9),
        "次中": (95.0, 95.8, 96.5),
    }
    seq = table.get(sort_grade, (95.0, 95.5, 96.0))
    idx = min(cycle_no - 1, len(seq) - 1)
    return seq[idx]


def reel_rpm_for_lane(lane: str) -> float:
    mapping = {
        "甲列": 142.0,
        "乙列": 138.0,
        "丙列": 135.0,
        "丁列": 132.0,
        "戊列": 130.0,
        "己列": 128.0,
    }
    return mapping.get(lane, 130.0)


def remaining_after_ship(current_m: float, ship_kg: float, denier: float) -> float:
    """按均纤粗算出库扣余米数。"""
    if denier <= 0 or ship_kg <= 0:
        return current_m
    grams_per_m = denier * 0.0111
    if grams_per_m <= 0:
        return current_m
    used_m = (ship_kg * 1000.0) / grams_per_m
    return max(0.0, round(current_m - used_m, 2))


def warehouse_slots() -> list[str]:
    rows = []
    for hall in ("南缫", "北缫", "东缫"):
        for rack in range(1, 9):
            for tier in ("上", "中", "下"):
                rows.append(f"{hall}-{rack:02d}-{tier}")
    return rows


def batch_sort_hints() -> list[dict[str, str]]:
    return [
        {"grade": "上茧", "defect": "≤3%", "note": "晶亮、上茧率高"},
        {"grade": "次上", "defect": "≤5%", "note": "轻微缩皱可接受"},
        {"grade": "上中", "defect": "≤8%", "note": "兼有中层茧"},
        {"grade": "次中", "defect": "≤12%", "note": "慎与上茧混批"},
    ]


def process_steps() -> list[dict[str, str]]:
    return [
        {"key": "sort", "label": "茧批分拣", "hint": "锁定后方可煮茧"},
        {"key": "cook", "label": "煮茧场次", "hint": "收锅后封存纤度"},
        {"key": "denier", "label": "纤度封存", "hint": "正式检前置"},
        {"key": "bobbin", "label": "落丝筒管", "hint": "绑定收锅场次"},
        {"key": "cohesion", "label": "抱合切断", "hint": "须已封存曲线"},
        {"key": "skein", "label": "丝绞入库", "hint": "写库位与余长"},
        {"key": "ship", "label": "出库扣余", "hint": "须正式合格检"},
        {"key": "board", "label": "黑板条干判级", "hint": "判级章未落禁入并丝"},
        {"key": "ply", "label": "并丝计划", "hint": "影子待排·章落原子升正"},
    ]


# silkreel-08：黑板条干检验班次与判级等级带。
BOARD_SHIFTS: tuple[str, ...] = ("甲班", "乙班", "丙班", "辛班")
BOARD_GRADES: tuple[str, ...] = ("优", "一", "二", "三", "等外")


def board_grade_from_metrics(
    evenness_cv: float, thin_places: int, thick_places: int, neps: int
) -> str:
    """黑板条干样的建议等级（仅供判级员参考；正式判级以落章为准）。

    口径：条干 CV 越小、粗细节/棉结越少等级越高；任一项触底即等外。
    """
    score = 0
    if evenness_cv <= 14.0:
        score += 3
    elif evenness_cv <= 16.5:
        score += 2
    elif evenness_cv <= 19.0:
        score += 1
    if thin_places <= 6:
        score += 2
    elif thin_places <= 12:
        score += 1
    if thick_places <= 4:
        score += 2
    elif thick_places <= 8:
        score += 1
    if neps <= 15:
        score += 2
    elif neps <= 25:
        score += 1
    if evenness_cv > 22.0 or thin_places >= 25 or thick_places >= 15 or neps >= 40:
        return "等外"
    if score >= 8:
        return "优"
    if score >= 6:
        return "一"
    if score >= 4:
        return "二"
    return "三"
"""缫丝业务不变量与口径。"""
from __future__ import annotations

from backend.silk_rules import HANDBOOK_EXTRA


class PolicyError(Exception):
    pass


def assert_batch_locked(batch: dict) -> None:
    if not batch.get("locked"):
        raise PolicyError("茧批分拣未锁定，禁止开煮茧场次")


def assert_cook_closed(session: dict) -> None:
    if not session.get("closed"):
        raise PolicyError("煮茧场次未收锅，禁止封存纤度曲线")


def assert_curve_sealed(curve: dict) -> None:
    if not curve.get("sealed"):
        raise PolicyError("纤度曲线未封存，禁止出具正式抱合检出证")


def assert_formal_cohesion(check: dict) -> None:
    if check.get("is_shadow") or not check.get("is_formal"):
        raise PolicyError("须绑定合格正式抱合检出证方可出库扣绞余长")
    if not check.get("qualified"):
        raise PolicyError("抱合检出未合格，禁止出库扣余")


def assert_board_grading_complete(board: dict) -> None:
    """silkreel-08 判级齐套闸：graded 标志 + 等级结论 + 判级章凭证三者齐备。

    事故口径「黑板条干未判级却入并丝计划」即本闸缺失。闸失败时正式并丝
    写入必须随事务回滚、正式栏零增；未判级并丝只许影子待排。
    """
    if not board:
        raise PolicyError("黑板条干记录不存在，禁止入并丝计划")
    if (
        int(board.get("graded") or 0) != 1
        or not (board.get("grade") or "").strip()
        or not (board.get("grade_token") or "").strip()
    ):
        raise PolicyError(
            "黑板条干未判级、判级章未落，禁止入正式并丝计划；"
            "未判级并丝只许影子待排，辛班不得借总览绿灯代排"
        )


def handbook_blocks() -> list[dict]:
    base = [
        {
            "title": "茧批锁定",
            "body": "分拣称重后核对笼数与上茧率，锁定后禁止改批。未锁批次煮茧入口拒写。",
        },
        {
            "title": "煮茧收锅",
            "body": "槽温空桩未接通时不得用缓存温度顶替。收锅后才能正式封存纤度曲线。",
        },
        {
            "title": "纤度封存",
            "body": "外置纤度仪未联机不得自动写入曲线点。正式抱合检须绑定已封存曲线。",
        },
        {
            "title": "丝绞发运",
            "body": "出库扣绞余长必须持合格正式抱合证，影子检不得顶替。",
        },
        {
            "title": "黑板条干与并丝（silkreel-08）",
            "body": "事故口径：辛班黑板条干未判级却入并丝计划。主链路「黑板条干未判级禁入并丝计划」：判级章未落，"
            "并丝只许进影子并丝匣影子待排，正式并丝栏升正前零改；确认升正须持锁「判级并丝锁」，"
            "判级齐套闸与正式栏写入同事务，失败则正式栏零增，并发双成必须被锁拦住。",
        },
    ]
    return base + list(HANDBOOK_EXTRA)


DOMAIN_BLURB = """
缫丝煮茧纤度封存与丝绞发运台，记录茧批分拣锁定、煮茧场次、纤度曲线封存、
筒管落丝、抱合切断检、丝绞入库与出库扣绞余长。强调封存戳与正式检的账实一致。
""".strip()
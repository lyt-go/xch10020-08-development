"""仪器资格核验：把「证书只能本仪器用、停用即冻结、补录不溯及」的规则集中在这里。

规则要点：
- 证书按仪器编号精确匹配，编号相近（如 E-4 与 E-40）不得互借有效期；
- 读数时刻必须落在标定日期与有效期至之间，且证书在读数所属测试开测之前已登记；
- 仪器任一标定记录带停用时间即视为该仪器已停用，停用后不能新开测试；
- 已开测后停用的在途测试，读数不予交付，但原读数随回执留痕，可回查。
"""
from __future__ import annotations

from typing import Any

from app.clock import parse_moment

EQUIPMENT_MODULE = "equipment_calib"
INSITU_MODULE = "in_situ_test"
RECEIPT_MODULE = "verification_receipt"

CALIB_STATUS_VALID = "已标定"
CALIB_STATUS_RETIRED = "不合格"


def find_deactivation(equip_no: str) -> dict[str, Any] | None:
    """返回该仪器编号下带停用时间的标定记录；没有停用记录返回 None。"""
    from app.store import store

    for row in store.rows(EQUIPMENT_MODULE):
        if str(row.get("仪器编号", "")).strip() == equip_no and row.get("停用时间"):
            return row
    return None


def is_equipment_retired(equip_no: str) -> bool:
    return find_deactivation(equip_no) is not None


def cert_covers_reading(
    calib: dict[str, Any],
    equip_no: str,
    reading_at: str,
    started_at: str | None,
) -> bool:
    """证书是否覆盖某次真实读数：同编号 + 已标定 + 区间覆盖读数时刻 + 开测前已登记。"""
    if str(calib.get("仪器编号", "")).strip() != equip_no:
        return False
    if calib.get("status") != CALIB_STATUS_VALID:
        return False
    reading = parse_moment(reading_at)
    if reading is None:
        return False
    calibrated_on = parse_moment(calib.get("标定日期"))
    valid_until = parse_moment(calib.get("有效期至"), end_of_day=True)
    if calibrated_on is None or valid_until is None:
        return False
    if not (calibrated_on <= reading <= valid_until):
        return False
    # 开测之后才补登进系统的证书，对本次读数没有溯及力。
    registered_at = parse_moment(calib.get("登记时刻"))
    started = parse_moment(started_at) if started_at else None
    if registered_at is not None and started is not None and registered_at > started:
        return False
    return True


def select_certificate(
    equip_no: str, reading_at: str, started_at: str | None
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """在同一仪器编号的记录里挑证书。

    返回 (选用证书或 None, 同编号全部已标定候选)；候选列表用于回执告知去哪里查待核证书。
    编号不同的记录完全不进入候选，杜绝编号相近设备互借有效期。
    """
    from app.store import store

    same_equip = [
        row for row in store.rows(EQUIPMENT_MODULE)
        if str(row.get("仪器编号", "")).strip() == equip_no
    ]
    candidates = [row for row in same_equip if row.get("status") == CALIB_STATUS_VALID]
    chosen = next(
        (row for row in candidates
         if cert_covers_reading(row, equip_no, reading_at, started_at)),
        None,
    )
    return chosen, candidates


def find_covering_certificate(
    equip_no: str, reading_at: str, started_at: str | None
) -> dict[str, Any] | None:
    """停用分支专用：按日期区间找读数当时实际依托的证书，不受停用后状态变更影响。

    仪器被停用后其标定记录状态会翻成「不合格」，但读数时刻的证书依据是历史事实，
    回执仍要快照这张证书；补录（开测后才登记）的证书依旧排除。
    """
    from app.store import store

    reading = parse_moment(reading_at)
    if reading is None:
        return None
    for row in store.rows(EQUIPMENT_MODULE):
        if str(row.get("仪器编号", "")).strip() != equip_no:
            continue
        calibrated_on = parse_moment(row.get("标定日期"))
        valid_until = parse_moment(row.get("有效期至"), end_of_day=True)
        if calibrated_on is None or valid_until is None:
            continue
        if not (calibrated_on <= reading <= valid_until):
            continue
        registered_at = parse_moment(row.get("登记时刻"))
        started = parse_moment(started_at) if started_at else None
        if registered_at is not None and started is not None and registered_at > started:
            continue
        return row
    return None

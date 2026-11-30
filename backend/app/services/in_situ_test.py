"""原位测试领域服务：开测与读数都要经过仪器资格核验，核验结论落成不可变回执。"""
from __future__ import annotations

from typing import Any

from app.clock import is_blank, now_text, parse_moment
from app.services.base import BaseModuleService
from app.services.errors import DomainRuleError
from app.services.verification import (
    RECEIPT_MODULE,
    find_covering_certificate,
    find_deactivation,
    is_equipment_retired,
    select_certificate,
)
from app.services.verification_receipt import DELIVERED, REJECTED, VerificationReceiptService
from app.store import store

ACTION_START = "开始测试"
ACTION_RECORD = "记录数据"
ACTION_ABNORMAL = "标记异常"


class InSituTestService(BaseModuleService):
    MODULE = "in_situ_test"
    ENTITY = "测试记录"
    OPERATION_TERM = "开始测试"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "测试编号", "测试钻孔", "测试类型", "测试深度", "仪器编号",
        "测试结果", "操作人", "测试日期", "开测时刻", "回执编号", "备注说明",
    ]
    REQUIRED_FIELDS = ["测试编号", "测试钻孔", "测试类型", "仪器编号"]
    STATUS_ORDER = ["待测试", "已测试", "已记录", "异常数据"]
    ACTION_RULES = {ACTION_START: "已测试", ACTION_RECORD: "已记录", ACTION_ABNORMAL: "异常数据"}
    NEGATIVE_ACTIONS = [ACTION_ABNORMAL]

    def __init__(self) -> None:
        self.receipts = VerificationReceiptService()

    # ------------------------------------------------------------------ 登记
    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        # 停用后的仪器不能开始新的原位测试：登记入口直接拦住，现场拿不到待测试单据。
        equip_no = str(values.get("仪器编号") or "").strip()
        with store.edit(self.MODULE):
            if equip_no and is_equipment_retired(equip_no):
                retired = find_deactivation(equip_no)
                raise DomainRuleError(
                    f"仪器 {equip_no} 已于 {retired.get('停用时间')} 停用，"
                    "停用后的仪器不能开始新的原位测试"
                )
            return self._create_entry(values)

    # ------------------------------------------------------------------ 动作
    def run_action(
        self,
        entry_id: int,
        action: str,
        values: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        values = values or {}
        try:
            if action == ACTION_RECORD:
                # 一次事务里同时写测试记录与回执，保证两者落在同一快照上。
                with store.edit(self.MODULE, "equipment_calib", RECEIPT_MODULE):
                    return self._record_reading(entry_id, values)
            with store.edit(self.MODULE):
                return self._run_action(entry_id, action, values)
        except DomainRuleError as exc:
            return None, str(exc)

    def _run_action(
        self,
        entry_id: int,
        action: str,
        values: dict[str, Any],
    ) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            raise DomainRuleError(f"{self.ENTITY} {entry_id} 不存在或已归档")
        if action not in self.ACTION_RULES:
            raise DomainRuleError(f"动作「{action}」不属于{self.MODULE}可执行范围")

        if action == ACTION_START:
            if entry.get("status") != "待测试":
                raise DomainRuleError(
                    f"测试 {entry.get('测试编号')} 当前状态为「{entry.get('status')}」，不能重复开始测试"
                )
            equip_no = str(entry.get("仪器编号") or "").strip()
            if is_equipment_retired(equip_no):
                retired = find_deactivation(equip_no)
                raise DomainRuleError(
                    f"仪器 {equip_no} 已于 {retired.get('停用时间')} 停用，"
                    "停用后的仪器不能开始新的原位测试"
                )
            at = _moment_from_values(values)
            entry["status"] = "已测试"
            entry["pending"] = True
            entry["abnormal"] = False
            entry["开测时刻"] = at
            return entry, f"测试 {entry['测试编号']} 已于 {at} 开测，仪器 {equip_no} 资格核验通过"

        if action == ACTION_ABNORMAL:
            if entry.get("status") == "已记录":
                raise DomainRuleError("已记录并交付的测试不能再标记异常")
            entry["status"] = "异常数据"
            entry["pending"] = True
            entry["abnormal"] = True
            return entry, f"测试 {entry.get('测试编号')} 已标记为异常数据"

        raise DomainRuleError(f"动作「{action}」请通过记录数据流程提交")

    # ---------------------------------------------------------- 读数与回执
    def _record_reading(
        self, entry_id: int, values: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            raise DomainRuleError(f"{self.ENTITY} {entry_id} 不存在或已归档")

        # 已经交付过的读数只回查原回执，重复提交不再产生新凭证，保证回执与测试一一对应。
        existing = self.receipts.delivered_receipt(int(entry["id"]))
        if existing is not None:
            return entry, (
                f"测试 {entry['测试编号']} 的读数已由回执 {existing['回执编号']} 交付，"
                "原回执不可改写，可在仪器使用核验回执中回查"
            )

        if entry.get("status") != "已测试":
            raise DomainRuleError(
                f"测试 {entry.get('测试编号')} 当前状态为「{entry.get('status')}」，"
                "只有已开测（已测试）的记录才能提交读数"
            )

        reading_at = _moment_from_values(values)
        value = str(values.get("测量值") or values.get("测试结果") or "").strip()
        if is_blank(value):
            raise DomainRuleError("缺少测量值，无法生成仪器使用核验回执")
        equip_no = str(entry.get("仪器编号") or "").strip()
        if not equip_no:
            raise DomainRuleError("该测试未绑定仪器编号，无法核对证书，读数不予交付")
        started_at = str(entry.get("开测时刻") or "")

        deactivation = find_deactivation(equip_no)
        cert, candidates = select_certificate(equip_no, reading_at, started_at)
        reading_location = f"仪器使用核验回执（按测试编号 {entry['测试编号']} 查询本次原读数）"
        retired_before_reading = False
        if deactivation is not None:
            retired_at = str(deactivation.get("停用时间") or "")
            retired_moment = parse_moment(retired_at)
            reading_moment = parse_moment(reading_at)
            retired_before_reading = (
                retired_moment is not None
                and reading_moment is not None
                and retired_moment <= reading_moment
            )

        # 停用优先：仪器在读数时刻之前停用，即使证书形式上仍在有效期内也不得交付。
        if retired_before_reading:
            # 停用会把证书状态翻成不合格，但读数当时的证书依据是历史事实，仍需快照。
            covering = find_covering_certificate(equip_no, reading_at, started_at)
            receipt = self._build_receipt(
                entry=entry,
                equip_no=equip_no,
                reading_at=reading_at,
                value=value,
                calib=covering,
                deactivation=deactivation,
                supplement=False,
                decision=REJECTED,
                conclusion=(
                    f"仪器 {equip_no} 已于 {retired_at} 停用，本次读数（{reading_at}，测量值 {value}）"
                    "在停用之后取得，读数不予交付；迟到/补录证书不能使在途测试直接变成已记录"
                ),
                reading_location=reading_location,
                cert_location=_cert_location(equip_no, candidates),
            )
            return None, (
                f"读数未交付：仪器已停用。回执 {receipt['回执编号']} 已留存原读数与停用记录，"
                f"原读数与待核证书可在回执及仪器标定模块（仪器编号 {equip_no}）回查"
            )

        # 读数时刻在停用之前（事后补报）：仪器当时仍合格，按读数时刻的证书依据核验，
        # 不受证书记录随后翻成「不合格」的影响；回执同时快照之后发生的停用记录。
        if deactivation is not None and cert is None:
            cert = find_covering_certificate(equip_no, reading_at, started_at)

        if cert is not None:
            retirement_note = (
                f"；仪器随后于 {deactivation.get('停用时间')} 停用，停用记录已随本回执快照，不影响本次读数资格"
                if deactivation is not None else ""
            )
            receipt = self._build_receipt(
                entry=entry,
                equip_no=equip_no,
                reading_at=reading_at,
                value=value,
                calib=cert,
                deactivation=deactivation,
                supplement=False,
                decision=DELIVERED,
                conclusion=(
                    f"仪器 {equip_no} 证书（仪器标定记录#{cert['id']}，有效期至 {cert.get('有效期至')}）"
                    f"覆盖读数时刻 {reading_at}，测量值 {value} 准予交付并记录{retirement_note}"
                ),
                reading_location=reading_location,
                cert_location=f"仪器标定记录#{cert['id']}（仪器编号 {equip_no}）",
            )
            entry["测试结果"] = value
            entry["status"] = "已记录"
            entry["pending"] = False
            entry["abnormal"] = False
            entry["回执编号"] = receipt["回执编号"]
            entry["回执id"] = receipt["id"]
            entry["引用证书id"] = receipt["calib_id"]
            return entry, (
                f"读数已交付：回执 {receipt['回执编号']} 关联测试 {entry['测试编号']} 与"
                f"仪器标定记录#{cert['id']}，测量值 {value} 已记录"
            )

        # 无可用证书：读数不进测试结果，只随回执留痕，等待人工补核。
        # 本回执没有引用任何证书，「证书补录」恒为 False；补录情况写进结论与待核定位。
        receipt = self._build_receipt(
            entry=entry,
            equip_no=equip_no,
            reading_at=reading_at,
            value=value,
            calib=None,
            deactivation=deactivation,
            supplement=False,
            decision=REJECTED,
            conclusion=(
                f"仪器 {equip_no} 在读数时刻 {reading_at} 没有可引用的有效标定证书"
                "（证书须为本仪器编号、覆盖读数时刻且在开测前已登记），测量值 "
                f"{value} 不予交付；后补录的证书不能改写本回执，仅可用于后续重新提交的核验"
            ),
            reading_location=reading_location,
            cert_location=_cert_location(equip_no, candidates),
        )
        return None, (
            f"读数未交付：缺少有效证书。回执 {receipt['回执编号']} 已留存原读数，"
            f"可按测试编号 {entry['测试编号']} 回查原读数与待核证书"
        )

    def _build_receipt(self, **kwargs: Any) -> dict[str, Any]:
        # 调用处按读数语义命名，这里映射到回执服务的持久化形参。
        payload = {
            "test_entry": kwargs["entry"],
            "equip_no": kwargs["equip_no"],
            "at": kwargs["reading_at"],
            "value": kwargs["value"],
            "decision": kwargs["decision"],
            "conclusion": kwargs["conclusion"],
            "reading_location": kwargs["reading_location"],
            "cert_location": kwargs["cert_location"],
            "calib": kwargs["calib"],
            "deactivation": kwargs["deactivation"],
            "supplement": kwargs["supplement"],
        }
        return self.receipts.append_receipt(**payload)


def _moment_from_values(values: dict[str, Any]) -> str:
    """动作可显式携带操作时刻（现场时间线重演/离线补报）；缺省取服务器当前时刻。"""
    explicit = str(values.get("操作时刻") or "").strip()
    if explicit:
        if parse_moment(explicit) is None:
            raise DomainRuleError(f"操作时刻格式无法识别：{explicit}，应为 YYYY-MM-DD HH:MM")
        return explicit
    return now_text()


def _cert_location(equip_no: str, candidates: list[dict[str, Any]]) -> str:
    if not candidates:
        return f"仪器标定模块按仪器编号 {equip_no} 查询，当前无该仪器的标定证书"
    ids = "、".join(f"#{row['id']}" for row in candidates)
    return f"仪器标定模块按仪器编号 {equip_no} 查询待核证书：{ids}"

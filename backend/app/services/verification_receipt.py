"""仪器使用核验回执：随原位测试「记录数据」动作生成，一经生效不可改写。

回执持久化三件现场事实：
1. 实测日期/时刻与测量值（读数即使不予交付也留痕，可回查原读数）；
2. 证书依据：只允许引用同一仪器编号、读数时刻在有效期内的标定记录，并快照其字段；
3. 停用记录：仪器在读数前已被停用的，回执记录停用时间与来源记录。

后补录的证书只会进入后续新回执，不能修改已经生效的回执；回执不接受外部登记或任何动作。
"""
from __future__ import annotations

from typing import Any

from app.clock import now_text, parse_moment
from app.services.base import BaseModuleService
from app.store import store

# 回执终态：创建即结论，不存在「待核验」中间态。
DELIVERED = "已交付"
REJECTED = "不予交付"


class VerificationReceiptService(BaseModuleService):
    MODULE = "verification_receipt"
    ENTITY = "仪器使用核验回执"
    OPERATION_TERM = "查看回执"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "回执编号", "测试编号", "仪器编号", "实测日期", "实测时刻", "测量值",
        "证书记录", "证书有效期至", "证书补录", "停用记录",
        "核验结论", "原读数定位", "待核证书定位", "备注说明",
    ]
    REQUIRED_FIELDS: list[str] = []
    STATUS_ORDER = ["已交付", "不予交付"]
    ACTION_RULES: dict[str, str] = {}
    NEGATIVE_ACTIONS: list[str] = []

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        # 回执是领域动作的附属凭证，不允许走通用登记接口手工编造。
        return None, ["核验回执只能由原位测试「记录数据」动作自动生成，不接受手工登记"]

    def run_action(self, entry_id: int, action: str, values: dict[str, Any] | None = None):
        return None, "核验回执一经生效即冻结，不支持任何动作；如需重新核验请在原位测试再次提交读数"

    def receipts_for_test(self, test_id: int) -> list[dict[str, Any]]:
        return [
            row for row in store.rows(self.MODULE)
            if row.get("test_id") == test_id
        ]

    def delivered_receipt(self, test_id: int) -> dict[str, Any] | None:
        return next(
            (row for row in self.receipts_for_test(test_id) if row.get("status") == DELIVERED),
            None,
        )

    def append_receipt(
        self,
        *,
        test_entry: dict[str, Any],
        equip_no: str,
        at: str,
        value: str,
        decision: str,
        conclusion: str,
        reading_location: str,
        cert_location: str,
        calib: dict[str, Any] | None,
        deactivation: dict[str, Any] | None,
        supplement: bool,
        remark: str = "",
    ) -> dict[str, Any]:
        """在调用方已开启的跨模块事务内追加一条不可变回执（快照字段，不存外键活引用）。"""
        rows = store.rows(self.MODULE)
        next_id = max((int(row.get("id", 0)) for row in rows), default=0) + 1
        receipt_no = f"RCP-{next_id:04d}"
        started_at = str(test_entry.get("开测时刻") or "")
        receipt = {
            "id": next_id,
            "status": decision,
            "pending": decision != DELIVERED,
            "abnormal": decision == REJECTED,
            "回执编号": receipt_no,
            "测试编号": str(test_entry.get("测试编号") or ""),
            "仪器编号": equip_no,
            "实测日期": at[:10],
            "实测时刻": at,
            "测量值": value,
            "证书记录": (
                f"仪器标定记录#{calib['id']}（{calib.get('标定日期', '')} 标定，有效期至 {calib.get('有效期至', '')}）"
                if calib else "无有效标定证书"
            ),
            "证书有效期至": str(calib.get("有效期至", "")) if calib else "",
            # 读数所属测试开测之后才登记进系统的证书，一律标记为补录证书。
            "证书补录": _is_supplement(calib, started_at) if calib else supplement,
            "停用记录": (
                f"仪器标定记录#{deactivation['id']}，停用时间 {deactivation.get('停用时间', '')}"
                if deactivation else "无停用记录"
            ),
            "核验结论": conclusion,
            "原读数定位": reading_location,
            "待核证书定位": cert_location,
            "备注说明": remark,
            # 内部关联键，供原位测试与重启后的回查精确匹配，不参与列表字段展示。
            "test_id": int(test_entry["id"]),
            "calib_id": int(calib["id"]) if calib else None,
            "deactivation_id": int(deactivation["id"]) if deactivation else None,
            "生成时刻": now_text(),
            "immutable": True,
        }
        rows.append(receipt)
        return receipt


def _is_supplement(calib: dict[str, Any] | None, started_at: str) -> bool:
    if not calib:
        return False
    registered = parse_moment(calib.get("登记时刻"))
    started = parse_moment(started_at)
    if registered is None or started is None:
        return False
    return registered > started

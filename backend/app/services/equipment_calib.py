"""仪器标定领域服务：证书登记时刻与停用时刻随记录持久化，供原位测试核验引用。"""
from __future__ import annotations

from typing import Any

from app.clock import now_text, parse_moment
from app.services.base import BaseModuleService
from app.services.errors import DomainRuleError
from app.store import store


class EquipmentCalibService(BaseModuleService):
    MODULE = "equipment_calib"
    ENTITY = "标定记录"
    OPERATION_TERM = "确认标定"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "仪器名称", "仪器编号", "标定日期", "标定结果", "有效期至",
        "标定人", "标定机构", "登记时刻", "停用时间", "备注说明",
    ]
    REQUIRED_FIELDS = ["仪器名称", "仪器编号", "标定日期"]
    STATUS_ORDER = ["待标定", "已标定", "已过期", "不合格"]
    ACTION_RULES = {"确认标定": "已标定", "标记过期": "已过期", "停用设备": "不合格"}
    NEGATIVE_ACTIONS = ["停用设备"]

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        try:
            with store.edit(self.MODULE):
                entry, missing = self._create_entry(values)
                if entry is not None:
                    # 登记时刻 = 证书进入本系统的时刻；补录证书就是靠它与开测时刻比较识别的。
                    entry["登记时刻"] = str(values.get("登记时刻") or now_text())
                    entry["停用时间"] = ""
                return entry, missing
        except DomainRuleError:
            raise

    def run_action(
        self,
        entry_id: int,
        action: str,
        values: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        values = values or {}
        try:
            with store.edit(self.MODULE):
                entry = store.find(self.MODULE, entry_id)
                if entry is None:
                    raise DomainRuleError(f"{self.ENTITY} {entry_id} 不存在或已归档")
                target = self.ACTION_RULES.get(action)
                if target is None:
                    raise DomainRuleError(f"动作「{action}」不属于{self.MODULE}可执行范围")

                if action == "停用设备":
                    if entry.get("停用时间"):
                        raise DomainRuleError(
                            f"仪器 {entry.get('仪器编号')} 已于 {entry['停用时间']} 停用，不能重复停用"
                        )
                    at = str(values.get("操作时刻") or now_text())
                    if parse_moment(at) is None:
                        raise DomainRuleError(f"操作时刻格式无法识别：{at}，应为 YYYY-MM-DD HH:MM")
                    entry["status"] = "不合格"
                    entry["pending"] = False
                    entry["abnormal"] = True
                    # 停用时间是核验在途测试资格的关键事实，必须随记录持久化。
                    entry["停用时间"] = at
                    return entry, (
                        f"仪器 {entry.get('仪器编号')} 已于 {at} 停用；"
                        "停用后不能新开原位测试，在途测试的读数按核验回执处理"
                    )

                entry["status"] = target
                entry["pending"] = target not in ("已确认", self.STATUS_ORDER[-1])
                entry["abnormal"] = action in self.NEGATIVE_ACTIONS
                return entry, f"{self.ENTITY}已{action}"
        except DomainRuleError as exc:
            return None, str(exc)

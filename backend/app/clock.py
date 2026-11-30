"""时间工具：统一解析日期/时间字符串，测试可通过动作入参指定操作时刻。"""
from __future__ import annotations

from datetime import datetime

# 业务数据里只出现这两种写法：纯日期（YYYY-MM-DD）或带分钟的时刻（YYYY-MM-DD HH:MM）。
_DATETIME_FORMATS = ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d")


def now_text() -> str:
    """当前操作时刻，精确到分钟。"""
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def parse_moment(value: object, *, end_of_day: bool = False) -> datetime | None:
    """把业务字段解析成可比较的 datetime；无法解析时返回 None，绝不猜测格式。"""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    for fmt in _DATETIME_FORMATS:
        try:
            moment = datetime.strptime(text, fmt)
        except ValueError:
            continue
        if fmt == "%Y-%m-%d" and end_of_day:
            return moment.replace(hour=23, minute=59, second=59)
        return moment
    return None


def is_blank(value: object) -> bool:
    return value is None or not str(value).strip()

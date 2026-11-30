"""领域规则异常：服务层抛出，路由层统一转成 ok=False 的动作回执，不在路由里写业务判断。"""
from __future__ import annotations


class DomainRuleError(Exception):
    """业务状态流转或核验规则不满足时抛出，消息可直接展示给现场人员。"""

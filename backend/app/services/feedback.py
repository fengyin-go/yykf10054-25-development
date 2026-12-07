"""纠错记录领域服务：字段、状态和动作来自业务配置，批量核收流程在 correction_flow。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class FeedbackService(BaseModuleService):
    MODULE = "feedback"
    ENTITY = "纠错"
    OPERATION_TERM = "纠错确认"
    ACTION_HOLD = None
    LIST_FIELDS = ["纠错编号", "错误预测", "正确故障", "纠正时间", "负责人", "附注"]
    REQUIRED_FIELDS = ["纠错编号", "错误预测", "正确故障"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"纠错确认": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        # 撤回一条已核收纠错时，需要在同一事务里联动凭据状态并刷新训练台账，
        # 因此把流程相关集合一并纳入事务快照。
        with store.edit_many([
            self.MODULE,
            "feedback_receipt",
            "feedback_batch",
            "training",
        ]):
            return self._run_action(entry_id, action)

    def after_action(self, entry: dict[str, Any], action: str) -> None:
        if action != "撤回记录":
            return
        # 延迟导入避免服务注册表与流程服务之间的循环依赖。
        from app.services.correction_flow import correction_flow

        correction_flow.handle_feedback_withdrawn(entry)

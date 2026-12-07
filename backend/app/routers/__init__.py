"""业务路由汇总：通用资源路由 + 纠错核收流程路由（固定路径需优先匹配）。"""
from __future__ import annotations

from app.routers import resource, workflow

# workflow 包含 /api/feedback/receipts 等固定路径，必须排在通用
# /api/{module}/{entry_id} 资源路由之前注册。
ROUTERS = [workflow, resource]

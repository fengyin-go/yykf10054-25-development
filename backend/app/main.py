"""故障诊断台 后端服务入口。

启动：uvicorn app.main:app --host 127.0.0.1 --port 8000
健康检查：GET /api/health
"""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.routers import ROUTERS
from app.scenario import ensure_scenario
from app.services import service_for
from app.store import store

app = FastAPI(title="故障诊断台", version="1.0.0")

# 启动即补齐批量核收端到端场景的真实样本（幂等，不覆盖流程状态）。
ensure_scenario()

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/api/health")
def health() -> dict[str, object]:
    """健康检查：确认服务已经监听、示例数据已经就绪。"""
    return {"ok": True, "app": settings.app_name, "modules": len(store.module_names())}


@app.get("/api/overview")
def overview() -> dict[str, object]:
    """运营概览：把各业务模块的待处理量汇总成看板卡片。

    feedback_batch / feedback_receipt 是纠错流程的内部台账集合，
    不对应左侧导航的业务模块，因此不在概览模块表中露出。
    """
    data = store.overview()
    data["modules"] = [m for m in data["modules"] if service_for(m["name"]) is not None]
    return data


# 资源路由含 /api/{module}，必须放在 health / overview 之后注册，
# 否则固定路径会被动态路径抢先匹配。
for module in ROUTERS:
    app.include_router(module.router)

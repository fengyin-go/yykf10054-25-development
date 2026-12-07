"""纠错批量核收、训练台账、纠错追溯与模型试算对照接口。

路由全部挂在 /api 下，且在资源路由之前注册，
避免 /api/feedback/receipts 这类固定路径被 /api/{module}/{entry_id} 抢先匹配。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.scenario import reset_scenario
from app.services.correction_flow import correction_flow

router = APIRouter(prefix="/api", tags=["纠错核收流程"])


class BatchIntakePayload(BaseModel):
    ids: list[int] = Field(default_factory=list)
    batch_no: str | None = None
    operator: str | None = None
    remark: str | None = None


class RetryPayload(BaseModel):
    operator: str | None = None


class TracePayload(BaseModel):
    prediction_ids: list[Any] = Field(default_factory=list)


class LedgerRefreshPayload(BaseModel):
    batch_no: str | None = None


class TrialPayload(BaseModel):
    prediction_id: Any | None = None
    features: dict[str, Any] | None = None
    batch_no: str | None = None
    use_corrections: bool = True


@router.post("/feedback/batch-intake")
def batch_intake(payload: BatchIntakePayload) -> dict[str, Any]:
    result = correction_flow.batch_intake(
        payload.ids,
        batch_no=payload.batch_no,
        operator=payload.operator,
        remark=payload.remark,
    )
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("message", "批量核收失败"))
    return result


@router.get("/feedback/batches")
def list_batches() -> dict[str, Any]:
    items = correction_flow.list_batches()
    return {"items": items, "total": len(items)}


@router.get("/feedback/batches/{batch_no}")
def get_batch(batch_no: str) -> dict[str, Any]:
    batch = correction_flow.get_batch(batch_no)
    if batch is None:
        raise HTTPException(status_code=404, detail=f"核收批次 {batch_no} 不存在")
    return {"ok": True, "batch": batch,
            "receipts": correction_flow.list_receipts(batch_no=batch_no)}


@router.post("/feedback/batches/{batch_no}/retry")
def retry_batch(batch_no: str, payload: RetryPayload | None = None) -> dict[str, Any]:
    result = correction_flow.retry_batch(batch_no)
    if result is None:
        raise HTTPException(status_code=404, detail=f"核收批次 {batch_no} 不存在，无法重试")
    return result


@router.get("/feedback/receipts")
def list_receipts(batch_no: str | None = None, state: str | None = None) -> dict[str, Any]:
    items = correction_flow.list_receipts(batch_no=batch_no, state=state)
    return {"items": items, "total": len(items)}


@router.get("/training/ledger")
def training_ledger(batch_no: str | None = None) -> dict[str, Any]:
    return correction_flow.training_ledger(batch_no)


@router.post("/training/ledger/refresh")
def refresh_ledger(payload: LedgerRefreshPayload | None = None) -> dict[str, Any]:
    batch_no = payload.batch_no if payload else None
    return correction_flow.materialize_latest(batch_no)


@router.get("/prediction/{prediction_id}/correction-trace")
def correction_trace_one(prediction_id: str) -> dict[str, Any]:
    chains = correction_flow.correction_trace([_coerce_id(prediction_id)])
    if not chains:
        raise HTTPException(status_code=404, detail=f"预测病例 {prediction_id} 不存在")
    return {"ok": True, "chain": chains[0]}


@router.post("/prediction/correction-trace")
def correction_trace_many(payload: TracePayload) -> dict[str, Any]:
    chains = correction_flow.correction_trace(payload.prediction_ids)
    return {"ok": True, "chains": chains, "total": len(chains)}


@router.get("/prediction/{prediction_id}/trial")
def prediction_trial(
    prediction_id: str,
    batch_no: str | None = None,
    use_corrections: bool = True,
) -> dict[str, Any]:
    result = correction_flow.prediction_trial(
        _coerce_id(prediction_id), batch_no=batch_no, use_corrections=use_corrections
    )
    if result is None:
        raise HTTPException(status_code=404, detail=f"预测病例 {prediction_id} 不存在")
    return {"ok": True, **result}


@router.post("/diagnosis/trial")
def diagnosis_trial(payload: TrialPayload) -> dict[str, Any]:
    if payload.features is not None:
        return correction_flow.trial_features(payload.features, batch_no=payload.batch_no)
    if payload.prediction_id is None:
        raise HTTPException(status_code=400, detail="需要提供 prediction_id 或 features 之一")
    result = correction_flow.prediction_trial(
        payload.prediction_id, batch_no=payload.batch_no, use_corrections=payload.use_corrections
    )
    if result is None:
        raise HTTPException(status_code=404, detail=f"预测病例 {payload.prediction_id} 不存在")
    return {"ok": True, **result}


@router.post("/diagnosis/trial-batch")
def diagnosis_trial_batch(payload: TracePayload) -> dict[str, Any]:
    results = []
    for raw_id in payload.prediction_ids:
        trial = correction_flow.prediction_trial(raw_id)
        if trial is not None:
            results.append(trial)
    return {"ok": True, "items": results, "total": len(results)}


@router.post("/scenario/reset")
def scenario_reset() -> dict[str, Any]:
    counts = reset_scenario()
    return {"ok": True, "message": "纠错核收演示场景已重置为初始状态", "counts": counts}


def _coerce_id(value: str) -> Any:
    """路径参数既可能是数字 id，也可能是 PRED-... 业务编号。"""
    try:
        return int(value)
    except (TypeError, ValueError):
        return value

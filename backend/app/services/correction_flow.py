"""纠错批量核收流程服务。

把多条「已确认」人工纠错批量送交训练人员：每条合法纠错生成一张逐条
核收凭据（receipt），训练台账只通过凭据挑选当轮每个病例的唯一生效标签，
再把该标签作为同输入样本送入试诊引擎。

关键不变量：

1. 草稿、已撤回、未确认、找不到原预测的纠错不得核收、不得影响试算；
2. 同一病例同一核收轮次只采纳一张凭据的标签（相反纠错按纠错时间取最新）；
3. 同一纠错全局最多一张有效凭据，批次失败重试只复用凭据，不新增、不重复加权；
4. 来源纠错事后撤回时，凭据联动失效，台账重新裁决。
"""
from __future__ import annotations

from datetime import datetime
import uuid
from typing import Any

from app.domain.diagnosis import compare_diagnosis
from app.scenario import SCENARIO_OPERATOR, ensure_scenario
from app.store import store

FEEDBACK = "feedback"
PREDICTION = "prediction"
TRAINING = "training"
BATCHES = "feedback_batch"
RECEIPTS = "feedback_receipt"

ACCEPTED_STATES = {"已确认"}
DRAFT = "草稿"
WITHDRAWN = "已撤回"


def now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def time_key(value: Any) -> datetime:
    """纠错时间可能是 '2026-12-04 16:40' 或 '2026-09-01'，统一可排序。"""
    if value is None or str(value).strip() == "":
        return datetime.min
    text = str(value).strip().replace("/", "-")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return datetime.min


class CorrectionFlowService:
    # ------------------------------------------------------------------ 批次
    def batch_intake(
        self,
        ids: list[int],
        *,
        batch_no: str | None = None,
        operator: str | None = None,
        remark: str | None = None,
    ) -> dict[str, Any]:
        ensure_scenario()
        try:
            selected = [int(item) for item in ids]
        except (TypeError, ValueError):
            return {"ok": False, "message": "核收选择必须是纠错记录 id 列表"}
        if not selected:
            return {"ok": False, "message": "请先在纠错列表勾选至少一条已确认纠错"}
        if len(set(selected)) != len(selected):
            # 同一次请求里重复勾选同一行：去重，避免重复处理。
            selected = list(dict.fromkeys(selected))

        if batch_no:
            existing = self.get_batch(batch_no)
            if existing is not None:
                return self._batch_payload(existing, replayed=True)

        batch_no = batch_no or f"BATCH-{datetime.now():%Y%m%d%H%M%S}-{uuid.uuid4().hex[:4]}"
        operator = operator or SCENARIO_OPERATOR
        with store.edit(BATCHES) as batches:
            batch_id = max((int(b.get("id", 0)) for b in batches), default=0) + 1
            batch = {
                "id": batch_id,
                "batch_no": batch_no,
                "status": "处理中",
                "round": f"ROUND-{datetime.now():%Y%m%d}",
                "operator": operator,
                "remark": remark or "",
                "ids": selected,
                "items": [],
                "created_at": now_text(),
                "updated_at": now_text(),
            }
            batches.append(batch)

        for feedback_id in selected:
            self._process_item(batch_id, feedback_id, operator)
        batch = self._finalize_batch(batch_id)
        self._materialize_batch(batch_no)
        return self._batch_payload(batch)

    def retry_batch(self, batch_no: str) -> dict[str, Any] | None:
        ensure_scenario()
        batch = self.get_batch(batch_no)
        if batch is None:
            return None
        for feedback_id in batch.get("ids", []):
            self._process_item(batch["id"], int(feedback_id), batch.get("operator") or SCENARIO_OPERATOR)
        batch = self._finalize_batch(batch["id"])
        self._materialize_batch(batch_no)
        return self._batch_payload(batch, retried=True)

    def list_batches(self) -> list[dict[str, Any]]:
        rows = list(store.rows(BATCHES))
        return sorted(rows, key=lambda b: int(b.get("id", 0)), reverse=True)

    def get_batch(self, batch_no: str) -> dict[str, Any] | None:
        return next((b for b in store.rows(BATCHES) if b.get("batch_no") == batch_no), None)

    def list_receipts(self, batch_no: str | None = None, state: str | None = None) -> list[dict[str, Any]]:
        rows = list(store.rows(RECEIPTS))
        if batch_no:
            rows = [r for r in rows if r.get("batch_no") == batch_no]
        if state:
            rows = [r for r in rows if r.get("state") == state]
        return sorted(rows, key=lambda r: int(r.get("id", 0)))

    # ------------------------------------------------------------- 单条核收
    def _process_item(self, batch_id: int, feedback_id: int, operator: str) -> dict[str, Any]:
        with store.edit_many([FEEDBACK, RECEIPTS, BATCHES]) as _snapshots:
            feedback = store.find(FEEDBACK, feedback_id)
            batch = store.find(BATCHES, batch_id)
            if batch is None:
                return {"feedback_id": feedback_id, "outcome": "error",
                        "reason": f"核收批次 {batch_id} 不存在"}
            if feedback is None:
                outcome = {
                    "feedback_id": feedback_id, "feedback_no": None,
                    "outcome": "error", "receipt_no": None,
                    "reason": f"纠错记录 {feedback_id} 不存在或已归档",
                }
                self._upsert_item(batch, outcome)
                return outcome

            # 幂等核心：同一纠错已有凭据（无论来自哪个批次）只复用，不新开凭据。
            existing = next(
                (r for r in store.rows(RECEIPTS)
                 if r.get("feedback_id") == feedback_id and r.get("state") != "作废"),
                None,
            )
            if existing is not None:
                self._annotate_feedback(feedback, existing)
                outcome = {
                    "feedback_id": feedback_id,
                    "feedback_no": feedback.get("纠错编号"),
                    "outcome": "reused",
                    "receipt_id": existing.get("id"),
                    "receipt_no": existing.get("receipt_no"),
                    "label": existing.get("label"),
                    "prediction_no": existing.get("prediction_no"),
                    "reason": "该纠错已核收，重试仅复用逐条核收凭据，不对样本额外加权",
                }
                self._upsert_item(batch, outcome)
                return outcome

            reason = self._eligibility_reason(feedback)
            if reason:
                outcome = {
                    "feedback_id": feedback_id,
                    "feedback_no": feedback.get("纠错编号"),
                    "outcome": "rejected",
                    "receipt_no": None,
                    "label": feedback.get("正确故障"),
                    "prediction_no": feedback.get("原预测编号") or feedback.get("错误预测"),
                    "reason": reason,
                }
                self._upsert_item(batch, outcome)
                return outcome

            prediction = self._resolve_prediction(feedback)
            if prediction is None:
                outcome = {
                    "feedback_id": feedback_id,
                    "feedback_no": feedback.get("纠错编号"),
                    "outcome": "rejected",
                    "receipt_no": None,
                    "label": feedback.get("正确故障"),
                    "prediction_no": feedback.get("原预测编号") or "",
                    "reason": "无原预测关联：找不到对应病例，不能核收、不能影响训练试算",
                }
                self._upsert_item(batch, outcome)
                return outcome

            receipts = store.rows(RECEIPTS)
            receipt_id = max((int(r.get("id", 0)) for r in receipts), default=0) + 1
            accepted_at = now_text()
            receipt_no = f"RCV-{datetime.now():%Y%m%d}-{receipt_id:04d}"
            receipt = {
                "id": receipt_id,
                "receipt_no": receipt_no,
                "batch_no": batch.get("batch_no"),
                "batch_id": batch_id,
                "feedback_id": feedback["id"],
                "feedback_no": feedback.get("纠错编号"),
                "prediction_id": prediction["id"],
                "prediction_no": prediction.get("预测编号"),
                "device_no": prediction.get("设备编号") or feedback.get("设备编号") or "",
                "label": str(feedback.get("正确故障") or "").strip(),
                "corrected_at": feedback.get("纠正时间", ""),
                "operator": operator,
                "accepted_at": accepted_at,
                "weight": 1,
                "state": "有效",
                "adoption_state": "待裁决",
                "adoption_reason": "",
                "input_snapshot": prediction.get("输入特征") or {},
            }
            receipts.append(receipt)
            self._annotate_feedback(feedback, receipt)
            outcome = {
                "feedback_id": feedback_id,
                "feedback_no": feedback.get("纠错编号"),
                "outcome": "accepted",
                "receipt_id": receipt_id,
                "receipt_no": receipt_no,
                "label": receipt["label"],
                "prediction_no": receipt["prediction_no"],
                "reason": "已核收并生成逐条纠错核收凭据，训练人员凭此办理采纳",
            }
            self._upsert_item(batch, outcome)
            return outcome

    @staticmethod
    def _eligibility_reason(feedback: dict[str, Any]) -> str:
        status = feedback.get("status")
        if status == DRAFT:
            return "草稿纠错尚未提交确认，不能批量核收，也不能影响新一轮训练试算"
        if status == WITHDRAWN:
            return "该纠错已被工程师撤回，不能核收"
        if status not in ACCEPTED_STATES:
            return f"纠错当前状态为「{status or '未知'}」，需先执行纠错确认"
        if not str(feedback.get("正确故障") or "").strip():
            return "缺少正确故障标签，无法核收"
        return ""

    @staticmethod
    def _annotate_feedback(feedback: dict[str, Any], receipt: dict[str, Any]) -> None:
        feedback["核收状态"] = "已核收"
        feedback["核收凭据号"] = receipt.get("receipt_no")
        feedback["核收批次"] = receipt.get("batch_no")
        feedback["核收时间"] = receipt.get("accepted_at")

    @staticmethod
    def _upsert_item(batch: dict[str, Any], outcome: dict[str, Any]) -> None:
        items = batch.setdefault("items", [])
        for index, item in enumerate(items):
            if item.get("feedback_id") == outcome["feedback_id"]:
                items[index] = outcome
                break
        else:
            items.append(outcome)
        batch["updated_at"] = now_text()

    def _finalize_batch(self, batch_id: int) -> dict[str, Any]:
        with store.edit(BATCHES) as _batches:
            batch = store.find(BATCHES, batch_id)
            items = batch.get("items", [])
            counts = {"accepted": 0, "reused": 0, "rejected": 0, "error": 0}
            for item in items:
                outcome = item.get("outcome")
                if outcome in counts:
                    counts[outcome] += 1
            if counts["error"]:
                batch["status"] = "部分失败"
            else:
                batch["status"] = "已完成"
            batch["counts"] = counts
            batch["updated_at"] = now_text()
            return dict(batch)

    def _batch_payload(self, batch: dict[str, Any], *, replayed: bool = False,
                        retried: bool = False) -> dict[str, Any]:
        receipts = self.list_receipts(batch_no=batch.get("batch_no"))
        total_legal = batch.get("counts", {}).get("accepted", 0) + batch.get("counts", {}).get("reused", 0)
        if replayed:
            message = f"批次 {batch['batch_no']} 已核收过，返回既有逐条凭据（幂等重放，未重复加权）"
        elif retried:
            message = f"批次 {batch['batch_no']} 重试完成：合法条目复用原凭据，未产生额外权重"
        else:
            message = (
                f"批次 {batch['batch_no']} 核收完成：新核收 {batch.get('counts', {}).get('accepted', 0)} 条，"
                f"复用 {batch.get('counts', {}).get('reused', 0)} 条，"
                f"不予核收 {batch.get('counts', {}).get('rejected', 0)} 条"
            )
        return {
            "ok": True,
            "message": message,
            "replayed": replayed,
            "retried": retried,
            "batch": batch,
            "results": batch.get("items", []),
            "receipts": sorted(receipts, key=lambda r: int(r.get("id", 0))),
            "legal_receipt_count": total_legal,
        }

    # ------------------------------------------------------------- 裁决与台账
    def _resolve_round(
        self,
        round_receipts: list[dict[str, Any]],
        feedback_by_id: dict[int, dict[str, Any]],
    ) -> tuple[dict[int, dict[str, Any]], dict[int, dict[str, str]]]:
        """同一病例当轮只允许一个生效人工标签；相反纠错按纠正时间取最新。"""
        groups: dict[int, list[dict[str, Any]]] = {}
        decisions: dict[int, dict[str, str]] = {}
        for receipt in round_receipts:
            rid = receipt["id"]
            feedback = feedback_by_id.get(int(receipt.get("feedback_id", -1)))
            source_ok = feedback is not None and feedback.get("status") == "已确认"
            if receipt.get("state") == "来源撤回" or not source_ok:
                decisions[rid] = {
                    "state": "来源撤回",
                    "reason": "来源纠错已撤回或状态不再是已确认，凭据不参与当轮采纳",
                }
                continue
            groups.setdefault(int(receipt["prediction_id"]), []).append(receipt)

        adopted: dict[int, dict[str, Any]] = {}
        for prediction_id, group in groups.items():
            group.sort(key=lambda r: (time_key(r.get("corrected_at")), int(r.get("feedback_id", 0))),
                       reverse=True)
            winner = group[0]
            adopted[prediction_id] = winner
            for index, receipt in enumerate(group):
                if receipt is winner:
                    if len(group) > 1:
                        second = group[1]
                        reason = (
                            f"同一病例存在 {len(group)} 条相反/冲突纠错，"
                            f"按纠错时间取最新凭据 {winner['receipt_no']}"
                            f"（{winner.get('corrected_at')}）为当轮唯一生效标签；"
                            f"较早凭据 {second['receipt_no']} 落选"
                        )
                    else:
                        reason = "该病例当轮仅有一条合法核收凭据，直接采纳"
                    decisions[receipt["id"]] = {"state": "生效采纳", "reason": reason}
                else:
                    decisions[receipt["id"]] = {
                        "state": "冲突落选",
                        "reason": f"同一病例当轮只能采用一个人工故障标签，"
                                  f"较晚凭据 {winner['receipt_no']} 优先",
                    }
        return adopted, decisions

    def _materialize_batch(self, batch_no: str) -> dict[str, Any]:
        """裁决并落库；若调用方已在事务快照中（如撤回联动），直接改快照。"""
        if store.active.get() is not None:
            return self._materialize_in_snapshots(batch_no)
        with store.edit_many([RECEIPTS, TRAINING, BATCHES]):
            return self._materialize_in_snapshots(batch_no)

    def _materialize_in_snapshots(self, batch_no: str) -> dict[str, Any]:
        """在当前事务快照内裁决并把生效标签写回训练样本与批次摘要。"""
        receipts = store.rows(RECEIPTS)
        feedback_by_id = {int(f["id"]): f for f in store.rows(FEEDBACK)}
        training_rows = store.rows(TRAINING)
        batches = store.rows(BATCHES)
        batch = next((b for b in batches if b.get("batch_no") == batch_no), None)
        if batch is None:
            return {"adopted": [], "decisions": {}}

        round_receipts = [r for r in receipts if r.get("batch_no") == batch_no]
        adopted, decisions = self._resolve_round(round_receipts, feedback_by_id)

        for receipt in round_receipts:
            decision = decisions.get(receipt["id"], {"state": "未生效", "reason": ""})
            receipt["adoption_state"] = decision["state"]
            receipt["adoption_reason"] = decision["reason"]

        effective_labels: list[dict[str, Any]] = []
        for prediction_id, receipt in adopted.items():
            prediction = self._find_prediction_by_id(prediction_id)
            prediction_no = receipt.get("prediction_no") or (prediction or {}).get("预测编号", "")
            sample = self._find_training_sample(training_rows, prediction_id, prediction_no)
            created = sample is None
            if created:
                sample_id = max((int(t.get("id", 0)) for t in training_rows), default=0) + 1
                sample = {"id": sample_id, "样本编号": f"TRAIN-CASE-{prediction_no}"}
                training_rows.append(sample)
            sample.update({
                "status": "已确认",
                "pending": False,
                "abnormal": False,
                "故障现象": self._sample_description(prediction, receipt),
                "标注类型": receipt["label"],
                "标注人员": receipt.get("operator") or SCENARIO_OPERATOR,
                "负责人": "训练组",
                "附注": (
                    f"训练台账经逐条核收凭据 {receipt['receipt_no']}（批次 {batch_no}）"
                    f"挑出当轮实际生效标签；样本权重恒为 1，批次重试不额外加权"
                ),
                "原预测id": prediction_id,
                "原预测编号": prediction_no,
                "设备编号": receipt.get("device_no") or (prediction or {}).get("设备编号", ""),
                "核收凭据号": receipt["receipt_no"],
                "核收批次": batch_no,
                "生效标签": receipt["label"],
                "采纳规则": decisions[receipt["id"]]["reason"],
                "样本权重": 1,
            })
            if created:
                # 新建样本才使用派生编号；既有场景样本保留原样本编号。
                sample["样本编号"] = f"TRAIN-CASE-{prediction_no}"
            effective_labels.append({
                "prediction_id": prediction_id,
                "prediction_no": prediction_no,
                "device_no": sample.get("设备编号", ""),
                "label": receipt["label"],
                "receipt_no": receipt["receipt_no"],
                "feedback_no": receipt["feedback_no"],
                "corrected_at": receipt.get("corrected_at"),
                "weight": 1,
                "sample_no": sample.get("样本编号"),
            })

        batch["effective_labels"] = effective_labels
        batch["materialized_at"] = now_text()
        return {"adopted": effective_labels, "decisions": decisions}

    def materialize_latest(self, batch_no: str | None = None) -> dict[str, Any]:
        """对外刷新入口：开事务把台账裁决结果落库。"""
        ensure_scenario()
        if batch_no is None:
            batches = self.list_batches()
            if not batches:
                return {"ok": True, "batch_no": None, "effective_labels": []}
            batch_no = batches[0]["batch_no"]
        with store.edit_many([RECEIPTS, TRAINING, BATCHES]):
            result = self._materialize_batch(batch_no)
        return {"ok": True, "batch_no": batch_no, **result}

    def training_ledger(self, batch_no: str | None = None) -> dict[str, Any]:
        """训练台账：逐条凭据 + 实际生效标签 + 同输入模型试算对照。"""
        ensure_scenario()
        batches = self.list_batches()
        if batch_no is None:
            batch = batches[0] if batches else None
        else:
            batch = self.get_batch(batch_no)
            if batch is None:
                return {"ok": False, "message": f"核收批次 {batch_no} 不存在"}
        if batch is None:
            return {
                "ok": True,
                "batch": None,
                "entries": [],
                "effective_labels": [],
                "guardrails": self.guardrail_summary(),
                "message": "还没有批量核收批次，请先在纠错记录中勾选已确认纠错并批量核收",
            }

        # 保证台账标签与最新撤回状态一致（只读计算，必要时由刷新接口落库）。
        receipts = [r for r in self.list_receipts(batch_no=batch["batch_no"])]
        feedback_by_id = {int(f["id"]): f for f in store.rows(FEEDBACK)}
        adopted, decisions = self._resolve_round(receipts, feedback_by_id)

        entries: list[dict[str, Any]] = []
        training_rows = store.rows(TRAINING)
        for receipt in sorted(receipts, key=lambda r: time_key(r.get("corrected_at"))):
            feedback = feedback_by_id.get(int(receipt["feedback_id"]))
            prediction = self._find_prediction_by_id(int(receipt["prediction_id"]))
            decision = decisions.get(receipt["id"], {"state": "未生效", "reason": ""})
            sample = self._find_training_sample(
                training_rows, int(receipt["prediction_id"]), receipt["prediction_no"]
            )
            entry = {
                "receipt_no": receipt["receipt_no"],
                "receipt_id": receipt["id"],
                "batch_no": receipt["batch_no"],
                "feedback_id": receipt["feedback_id"],
                "feedback_no": receipt["feedback_no"],
                "feedback_status": (feedback or {}).get("status") or "缺失",
                "prediction_id": receipt["prediction_id"],
                "prediction_no": receipt["prediction_no"],
                "device_no": receipt.get("device_no") or (prediction or {}).get("设备编号", ""),
                "corrected_at": receipt.get("corrected_at"),
                "receipt_label": receipt["label"],
                "operator": receipt.get("operator"),
                "accepted_at": receipt.get("accepted_at"),
                "weight": receipt.get("weight", 1),
                "adopted": decision["state"] == "生效采纳",
                "decision_state": decision["state"],
                "decision_reason": decision["reason"],
                "input": (prediction or {}).get("输入特征") or receipt.get("input_snapshot") or {},
                "sample_no": (sample or {}).get("样本编号") or f"TRAIN-CASE-{receipt['prediction_no']}",
            }
            if entry["adopted"] and prediction is not None:
                sample = self._receipt_sample(receipt)
                entry["trial_compare"] = compare_diagnosis(prediction, [sample])
            entries.append(entry)

        effective_labels = [
            {
                "prediction_id": pid,
                "prediction_no": r["prediction_no"],
                "device_no": r.get("device_no"),
                "label": r["label"],
                "receipt_no": r["receipt_no"],
                "feedback_no": r["feedback_no"],
                "corrected_at": r.get("corrected_at"),
                "weight": r.get("weight", 1),
                "sample_no": (
                    self._find_training_sample(training_rows, pid, r["prediction_no"]) or {}
                ).get("样本编号") or f"TRAIN-CASE-{r['prediction_no']}",
            }
            for pid, r in sorted(adopted.items(), key=lambda kv: kv[1]["prediction_no"])
        ]
        weight_check = [
            {
                "prediction_no": item["prediction_no"],
                "receipt_count": sum(
                    1 for e in entries
                    if e["prediction_no"] == item["prediction_no"] and e["adopted"]
                ),
                "total_weight": sum(
                    float(e["weight"]) for e in entries
                    if e["prediction_no"] == item["prediction_no"] and e["adopted"]
                ),
            }
            for item in effective_labels
        ]
        return {
            "ok": True,
            "batch": batch,
            "entries": entries,
            "effective_labels": effective_labels,
            "weight_check": weight_check,
            "guardrails": self.guardrail_summary(),
        }

    def guardrail_summary(self) -> list[dict[str, Any]]:
        """扫描全部纠错，标出草稿/无原预测/已撤回等不能影响试算的条目。"""
        ensure_scenario()
        result = []
        for feedback in store.rows(FEEDBACK):
            reason = ""
            status = feedback.get("status")
            prediction = self._resolve_prediction(feedback)
            if status == DRAFT:
                reason = "草稿纠错：未走完确认，不核收、不进试算"
            elif status == WITHDRAWN:
                reason = "已撤回纠错：凭据联动失效"
            elif status not in ACCEPTED_STATES:
                reason = f"状态为「{status}」，尚未确认"
            elif prediction is None:
                reason = "已确认但无原预测关联，不能影响新一轮训练试算"
            if reason:
                result.append({
                    "feedback_id": feedback["id"],
                    "feedback_no": feedback.get("纠错编号"),
                    "status": status,
                    "label": feedback.get("正确故障"),
                    "corrected_at": feedback.get("纠正时间"),
                    "reason": reason,
                })
        return result

    # ------------------------------------------------------------- 撤回联动
    def handle_feedback_withdrawn(self, feedback: dict[str, Any]) -> None:
        """由 FeedbackService 撤回动作在同一事务快照内调用。"""
        for receipt in store.rows(RECEIPTS):
            if receipt.get("feedback_id") == feedback.get("id") and receipt.get("state") == "有效":
                receipt["state"] = "来源撤回"
                receipt["withdrawn_at"] = now_text()
        batches = store.rows(BATCHES)
        if batches:
            latest = max(batches, key=lambda b: int(b.get("id", 0)))
            self._materialize_batch(latest["batch_no"])

    # ------------------------------------------------------------- 追溯与试诊
    def correction_trace(self, prediction_ids: list[Any]) -> list[dict[str, Any]]:
        ensure_scenario()
        chains: list[dict[str, Any]] = []
        for raw_id in prediction_ids:
            prediction = self._find_prediction(raw_id)
            if prediction is None:
                continue
            corrections = [
                feedback for feedback in store.rows(FEEDBACK)
                if self._feedback_links_prediction(feedback, prediction)
            ]
            corrections.sort(key=lambda f: time_key(f.get("纠正时间")))
            receipt_by_feedback = {
                int(r.get("feedback_id", -1)): r for r in store.rows(RECEIPTS)
            }
            chain_items = []
            for feedback in corrections:
                receipt = receipt_by_feedback.get(int(feedback["id"]))
                chain_items.append({
                    "feedback_id": feedback["id"],
                    "feedback_no": feedback.get("纠错编号"),
                    "label": feedback.get("正确故障"),
                    "corrected_at": feedback.get("纠正时间"),
                    "time_sort": time_key(feedback.get("纠正时间")).strftime("%Y-%m-%d %H:%M:%S"),
                    "operator": feedback.get("负责人"),
                    "status": feedback.get("status"),
                    "abnormal": bool(feedback.get("abnormal")),
                    "note": feedback.get("附注"),
                    "receipt_no": receipt.get("receipt_no") if receipt else None,
                    "receipt_state": receipt.get("state") if receipt else None,
                    "adoption_state": receipt.get("adoption_state") if receipt else None,
                })
            chains.append({
                "prediction_id": prediction["id"],
                "prediction_no": prediction.get("预测编号"),
                "device_no": prediction.get("设备编号"),
                "predicted_fault": prediction.get("预测故障"),
                "predicted_confidence": prediction.get("置信度值"),
                "diagnosis_basis": prediction.get("故障依据") or [],
                "input": prediction.get("输入特征") or {},
                "corrections": chain_items,
                "trace_hint": "按纠错时间升序逐条追到原预测；每条纠错均可凭核收凭据号回溯",
            })
        return chains

    def prediction_trial(
        self,
        prediction_id: Any,
        batch_no: str | None = None,
        use_corrections: bool = True,
    ) -> dict[str, Any] | None:
        ensure_scenario()
        prediction = self._find_prediction(prediction_id)
        if prediction is None:
            return None
        round_batch = self._resolve_round_batch(batch_no)
        samples: list[dict[str, Any]] = []
        used_batch = None
        if use_corrections and round_batch is not None:
            used_batch = round_batch.get("batch_no")
            receipts = [r for r in store.rows(RECEIPTS) if r.get("batch_no") == used_batch]
            feedback_by_id = {int(f["id"]): f for f in store.rows(FEEDBACK)}
            adopted, _ = self._resolve_round(receipts, feedback_by_id)
            winner = adopted.get(int(prediction["id"]))
            if winner is not None:
                samples.append(self._receipt_sample(winner))
        comparison = compare_diagnosis(prediction, samples)
        comparison["batch_no"] = used_batch
        comparison["use_corrections"] = use_corrections
        comparison["guardrails"] = self.guardrail_summary()
        return comparison

    def trial_features(self, features: dict[str, Any], batch_no: str | None = None) -> dict[str, Any]:
        ensure_scenario()
        round_batch = self._resolve_round_batch(batch_no)
        samples: list[dict[str, Any]] = []
        if round_batch is not None:
            receipts = [r for r in store.rows(RECEIPTS) if r.get("batch_no") == round_batch["batch_no"]]
            feedback_by_id = {int(f["id"]): f for f in store.rows(FEEDBACK)}
            adopted, _ = self._resolve_round(receipts, feedback_by_id)
            samples = [self._receipt_sample(r) for r in adopted.values()]
        from app.domain.diagnosis import diagnose_trial
        result = diagnose_trial(features, samples).to_dict()
        return {"ok": True, "input": features, "trial": result,
                "batch_no": round_batch.get("batch_no") if round_batch else None}

    # ------------------------------------------------------------- 关联工具
    def _resolve_round_batch(self, batch_no: str | None) -> dict[str, Any] | None:
        if batch_no:
            return self.get_batch(batch_no)
        batches = self.list_batches()
        return batches[0] if batches else None

    def _find_prediction(self, raw_id: Any) -> dict[str, Any] | None:
        prediction = self._find_prediction_by_id(raw_id)
        if prediction is not None:
            return prediction
        text = str(raw_id or "").strip()
        if not text:
            return None
        return next((p for p in store.rows(PREDICTION) if p.get("预测编号") == text), None)

    @staticmethod
    def _find_prediction_by_id(prediction_id: Any) -> dict[str, Any] | None:
        try:
            return store.find(PREDICTION, int(prediction_id))
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _find_training_sample(
        training_rows: list[dict[str, Any]], prediction_id: int, prediction_no: str
    ) -> dict[str, Any] | None:
        """按病例 id 找对应训练样本；兼容 TRAIN-CASE-FAN-0701 这类场景编号。"""
        match = next((t for t in training_rows if t.get("原预测id") == prediction_id), None)
        if match is not None:
            return match
        candidates = {
            f"TRAIN-CASE-{prediction_no}",
            f"TRAIN-CASE-{str(prediction_no).removeprefix('PRED-')}",
        }
        return next((t for t in training_rows if t.get("样本编号") in candidates), None)

    @staticmethod
    def _resolve_prediction(feedback: dict[str, Any]) -> dict[str, Any] | None:
        raw_id = feedback.get("原预测id")
        if raw_id not in (None, ""):
            prediction = store.find(PREDICTION, int(raw_id))
            if prediction is not None:
                return prediction
        code = str(feedback.get("原预测编号") or "").strip()
        if code:
            prediction = next((p for p in store.rows(PREDICTION) if p.get("预测编号") == code), None)
            if prediction is not None:
                return prediction
        # 兼容把原预测编号直接写在「错误预测」字段里的记录。
        wrong = str(feedback.get("错误预测") or "").strip()
        if wrong:
            return next((p for p in store.rows(PREDICTION) if p.get("预测编号") == wrong), None)
        return None

    @staticmethod
    def _feedback_links_prediction(feedback: dict[str, Any], prediction: dict[str, Any]) -> bool:
        if feedback.get("原预测id") not in (None, "") and int(feedback["原预测id"]) == int(prediction["id"]):
            return True
        code = prediction.get("预测编号")
        if code and str(feedback.get("原预测编号") or "").strip() == code:
            return True
        return str(feedback.get("错误预测") or "").strip() == code

    @staticmethod
    def _receipt_sample(receipt: dict[str, Any]) -> dict[str, Any]:
        return {
            "receipt_no": receipt["receipt_no"],
            "feedback_no": receipt["feedback_no"],
            "label": receipt["label"],
            "batch_no": receipt.get("batch_no", ""),
            "weight": float(receipt.get("weight", 1) or 1),
            "input": receipt.get("input_snapshot") or {},
            "adopted": receipt.get("adoption_state") == "生效采纳",
        }

    @staticmethod
    def _sample_description(prediction: dict[str, Any] | None, receipt: dict[str, Any]) -> str:
        if prediction and prediction.get("故障现象"):
            return str(prediction["故障现象"])
        features = receipt.get("input_snapshot") or {}
        if features:
            return "；".join(f"{key}={value}" for key, value in features.items())
        return f"病例 {receipt.get('prediction_no')} 的同输入真实样本"


correction_flow = CorrectionFlowService()

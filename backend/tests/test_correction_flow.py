"""批量核收纠错端到端验收场景测试。

覆盖任务描述中的完整主线：
选择两个相反纠错 + 另一台设备的合法纠错 → 处理中撤回第一份 →
批量核收生成逐条凭据 → 训练台账实际标签 → 同输入模型试算对照故障依据 →
批次失败重试幂等、已核收条目不重复加权 → 草稿/无原预测不影响试算。
"""
from __future__ import annotations

import pytest

from app.scenario import reset_scenario
from app.services import SERVICES
from app.services.correction_flow import correction_flow as cf
from app.store import store

FAN_CASE = "PRED-FAN-0701"
PUMP_CASE = "PRED-PMP-0702"
FB_A = 101  # FB-20261201-01 转子不平衡（第一份，相反纠错，被撤回）
FB_B = 102  # FB-20261204-02 联轴器不对中（第二份，最终生效）
FB_C = 103  # FB-20261205-03 机械密封泄漏（另一台设备合法纠错）
FB_DRAFT = 104
FB_NO_PRED = 105


@pytest.fixture(autouse=True)
def reset_demo_scenario():
    reset_scenario()
    yield


def _outcome_map(result: dict) -> dict[int, dict]:
    return {int(item["feedback_id"]): item for item in result["results"]}


class TestCorrectionBatchIntake:
    def test_withdraw_first_during_flow_then_batch(self):
        # 处理过程中工程师撤回第一份相反纠错。
        entry, message = SERVICES["feedback"].run_action(FB_A, "撤回记录")
        assert entry is not None and entry["status"] == "已撤回"
        assert "撤回" in message

        result = cf.batch_intake([FB_A, FB_B, FB_C], operator="训练员·林训")
        assert result["ok"] is True
        outcomes = _outcome_map(result)

        # 已撤回的第一份不予核收；另外两条生成逐条凭据。
        assert outcomes[FB_A]["outcome"] == "rejected"
        assert "撤回" in outcomes[FB_A]["reason"]
        assert outcomes[FB_B]["outcome"] == "accepted"
        assert outcomes[FB_C]["outcome"] == "accepted"
        receipt_b = outcomes[FB_B]["receipt_no"]
        receipt_c = outcomes[FB_C]["receipt_no"]
        assert receipt_b and receipt_c and receipt_b != receipt_c

        # 凭据落到 feedback_receipt 集合，每条权重恒为 1。
        receipts = store.rows("feedback_receipt")
        assert len(receipts) == 2
        assert all(r["weight"] == 1 for r in receipts)
        assert {r["receipt_no"] for r in receipts} == {receipt_b, receipt_c}

        # 训练台账：同一病例只有一个当轮生效标签。
        ledger = cf.training_ledger()
        effective = {item["prediction_no"]: item for item in ledger["effective_labels"]}
        assert set(effective) == {FAN_CASE, PUMP_CASE}
        assert effective[FAN_CASE]["label"] == "联轴器不对中"
        assert effective[FAN_CASE]["receipt_no"] == receipt_b
        assert effective[PUMP_CASE]["label"] == "机械密封泄漏"
        assert effective[PUMP_CASE]["receipt_no"] == receipt_c
        assert all(check["total_weight"] == 1.0 for check in ledger["weight_check"])

        # 训练模块（训练台账数据源）里的实际标签已被凭据挑出并刷新。
        training = {t["样本编号"]: t for t in store.rows("training") if t.get("场景标记")}
        assert training["TRAIN-CASE-FAN-0701"]["标注类型"] == "联轴器不对中"
        assert training["TRAIN-CASE-FAN-0701"]["核收凭据号"] == receipt_b
        assert training["TRAIN-CASE-FAN-0701"]["样本权重"] == 1
        assert training["TRAIN-CASE-PMP-0702"]["标注类型"] == "机械密封泄漏"
        assert training["TRAIN-CASE-PMP-0702"]["核收凭据号"] == receipt_c

        # 模型试算：同样输入对照当前输出的故障依据，诊断被生效纠错改变。
        trial_fan = cf.prediction_trial(101)
        assert trial_fan["current"]["label"] == "轴承磨损"
        assert trial_fan["changed"] is True
        assert trial_fan["trial"]["label"] == "联轴器不对中"
        influences = {i["receipt_no"]: i for i in trial_fan["trial"]["influences"]}
        assert receipt_b in influences
        assert influences[receipt_b]["label"] == "联轴器不对中"
        assert influences[receipt_b]["contribution"] > 0
        # 当前依据仍保留粗粒度证据，试算依据新增 2×/轴向证据。
        diff_rules = {e["rule_id"] for e in trial_fan["basis_diff"]["added_evidence"]}
        assert "RULE-2X-MISALIGN" in diff_rules
        assert "RULE-AXIAL-MISALIGN" in diff_rules

        trial_pump = cf.prediction_trial(102)
        assert trial_pump["current"]["label"] == "气蚀"
        assert trial_pump["trial"]["label"] == "机械密封泄漏"
        pump_influences = {i["receipt_no"] for i in trial_pump["trial"]["influences"]}
        assert receipt_c in pump_influences

        # 病例列表多选后按纠错时间逐条追到原预测。
        chains = cf.correction_trace([101, 102])
        assert [c["prediction_no"] for c in chains] == [FAN_CASE, PUMP_CASE]
        fan_chain = chains[0]["corrections"]
        fan_ids = [c["feedback_id"] for c in fan_chain]
        # 时间升序：A(12-01) < B(12-04) < 草稿(12-06)。
        assert fan_ids.index(FB_A) < fan_ids.index(FB_B) < fan_ids.index(FB_DRAFT)
        a_trace = next(c for c in fan_chain if c["feedback_id"] == FB_A)
        assert a_trace["status"] == "已撤回" and a_trace["receipt_no"] is None


class TestConflictAndWithdrawal:
    def test_two_opposite_corrections_one_label_then_withdraw_first(self):
        result = cf.batch_intake([FB_A, FB_B, FB_C])
        batch_no = result["batch"]["batch_no"]

        ledger = cf.training_ledger(batch_no)
        fan_entries = [e for e in ledger["entries"] if e["prediction_no"] == FAN_CASE]
        adopted = [e for e in fan_entries if e["adopted"]]
        # 同一病例两条相反纠错，当轮只采纳时间较晚的第二份。
        assert len(adopted) == 1
        assert adopted[0]["feedback_no"] == "FB-20261204-02"
        loser = next(e for e in fan_entries if not e["adopted"])
        assert loser["decision_state"] == "冲突落选"

        # 批量核收当前结果后，工程师撤回第一份 → 凭据联动失效，标签不变。
        SERVICES["feedback"].run_action(FB_A, "撤回记录")
        ledger2 = cf.training_ledger(batch_no)
        effective = {e["prediction_no"]: e["label"] for e in ledger2["effective_labels"]}
        assert effective == {FAN_CASE: "联轴器不对中", PUMP_CASE: "机械密封泄漏"}
        receipt_a = next(r for r in store.rows("feedback_receipt") if r["feedback_id"] == FB_A)
        assert receipt_a["state"] == "来源撤回"
        receipt_b = next(r for r in store.rows("feedback_receipt") if r["feedback_id"] == FB_B)
        assert receipt_b["state"] == "有效" and receipt_b["adoption_state"] == "生效采纳"

        # 撤回联动已把训练样本刷新为唯一生效标签。
        training = {t["样本编号"]: t for t in store.rows("training") if t.get("场景标记")}
        assert training["TRAIN-CASE-FAN-0701"]["标注类型"] == "联轴器不对中"


class TestIdempotentRetry:
    def test_retry_and_replay_never_double_weight(self):
        result = cf.batch_intake([FB_A, FB_B, FB_C])
        batch_no = result["batch"]["batch_no"]
        receipt_count = len(store.rows("feedback_receipt"))
        assert receipt_count == 3

        retry1 = cf.retry_batch(batch_no)
        retry2 = cf.retry_batch(batch_no)
        assert len(store.rows("feedback_receipt")) == receipt_count
        assert {i["outcome"] for i in retry1["results"]} == {"reused"}
        assert {i["outcome"] for i in retry2["results"]} == {"reused"}

        # 同批次号重复提交走幂等重放。
        replay = cf.batch_intake([FB_A, FB_B, FB_C], batch_no=batch_no)
        assert replay["replayed"] is True
        assert len(store.rows("feedback_receipt")) == 3

        ledger = cf.training_ledger(batch_no)
        assert all(check["total_weight"] == 1.0 for check in ledger["weight_check"])
        for entry in ledger["entries"]:
            if entry["adopted"]:
                assert len(entry["trial_compare"]["trial"]["influences"]) == 1

    def test_failed_batch_retry_reuses_accepted_legal_items(self, monkeypatch):
        # 让第三条处理（合法条目 FB_C 的首次处理）抛错，模拟批次中途失败。
        calls = {"n": 0}
        original = cf._process_item

        def flaky(batch_id, feedback_id, operator):
            calls["n"] += 1
            if feedback_id == FB_C and calls["n"] == 3:
                raise RuntimeError("simulated batch failure")
            return original(batch_id, feedback_id, operator)

        monkeypatch.setattr(cf, "_process_item", flaky)
        with pytest.raises(RuntimeError):
            cf.batch_intake([FB_A, FB_B, FB_C])

        # 前两条已核收并持久化；批次停在处理中。
        assert len(store.rows("feedback_receipt")) == 2
        batch = cf.list_batches()[0]
        assert batch["status"] == "处理中"
        monkeypatch.undo()

        retry = cf.retry_batch(batch["batch_no"])
        outcomes = _outcome_map(retry)
        assert outcomes[FB_A]["outcome"] == "reused"
        assert outcomes[FB_B]["outcome"] == "reused"
        assert outcomes[FB_C]["outcome"] == "accepted"
        # 重试后总共仍只有三张凭据，已核收合法条目没有新增/加权。
        assert len(store.rows("feedback_receipt")) == 3
        ledger = cf.training_ledger(batch["batch_no"])
        assert all(check["total_weight"] == 1.0 for check in ledger["weight_check"])
        labels = {e["prediction_no"]: e["label"] for e in ledger["effective_labels"]}
        assert labels[PUMP_CASE] == "机械密封泄漏"
        assert labels[FAN_CASE] == "联轴器不对中"


class TestGuardrails:
    def test_draft_and_linkless_corrections_cannot_affect_trial(self):
        result = cf.batch_intake([FB_DRAFT, FB_NO_PRED])
        outcomes = _outcome_map(result)
        assert outcomes[FB_DRAFT]["outcome"] == "rejected"
        assert "草稿" in outcomes[FB_DRAFT]["reason"]
        assert outcomes[FB_NO_PRED]["outcome"] == "rejected"
        assert "原预测" in outcomes[FB_NO_PRED]["reason"]
        assert store.rows("feedback_receipt") == []

        # 没有任何生效凭据时，试算不携带纠错样本，影响列表为空。
        trial = cf.prediction_trial(101)
        assert trial["trial"]["influences"] == []
        assert trial["trial"]["label"] == "轴承磨损"  # 纯规则平局取在线旧标签方向

        guard = {g["feedback_no"]: g["reason"] for g in cf.guardrail_summary()}
        assert "草稿纠错" in guard["FB-20261206-04"]
        assert "无原预测" in guard["FB-20261206-05"]

    def test_empty_selection_rejected(self):
        result = cf.batch_intake([])
        assert result["ok"] is False

    def test_trace_and_trial_accept_business_codes_and_unknown(self):
        chains = cf.correction_trace(["PRED-FAN-0701", "NOT-A-CASE"])
        assert len(chains) == 1
        assert chains[0]["prediction_no"] == FAN_CASE
        trial = cf.prediction_trial("PRED-FAN-0701")
        assert trial is not None and trial["prediction_no"] == FAN_CASE
        assert cf.prediction_trial(999999) is None
        # 无原预测文本（占位数据）不会抛异常，只是追不到链。
        assert cf.correction_trace(["纠错记录样例1"]) == []

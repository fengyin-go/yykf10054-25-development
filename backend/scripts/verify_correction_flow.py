#!/usr/bin/env python3
"""批量核收纠错端到端 HTTP 验收脚本（仅用标准库）。

用法：
    python3 scripts/verify_correction_flow.py [base_url]

它会重置演示场景，然后按任务描述的主线打真实接口并断言：
选择两个相反纠错 + 另一台设备的合法纠错、处理中撤回第一份、
批量核收逐条凭据、失败/重复重试不额外加权、训练台账实际标签、
同输入模型试算对照故障依据、纠错时间追溯原预测、草稿/无原预测不生效。
"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
FAILS: list[str] = []
CHECKS = 0


def call(method: str, path: str, body: dict | None = None):
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        f"{BASE}{path}", data=data, method=method,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8") or "{}")


def check(name: str, condition: bool, detail: str = "") -> None:
    global CHECKS
    CHECKS += 1
    if condition:
        print(f"  PASS  {name}")
    else:
        FAILS.append(f"{name} {detail}")
        print(f"  FAIL  {name} :: {detail}")


def section(title: str) -> None:
    print(f"\n=== {title} ===")


def run_cycle(order: str) -> None:
    section(f"场景循环：{order}")
    status, reset = call("POST", "/api/scenario/reset")
    check("重置场景 200", status == 200 and reset.get("ok") is True, str(reset))

    batch_no = f"BATCH-ACCEPT-{order}"
    if order == "withdraw-first":
        status, acted = call("POST", "/api/feedback/101/actions", {"action": "撤回记录"})
        check("撤回第一份纠错 FB-...-01", status == 200 and acted.get("ok") is True
              and acted["entry"]["status"] == "已撤回", str(acted)[:200])

    status, batch = call("POST", "/api/feedback/batch-intake",
                         {"ids": [101, 102, 103], "batch_no": batch_no,
                          "operator": "训练员·林训"})
    check("批量核收返回 ok", status == 200 and batch.get("ok") is True, str(batch)[:300])
    outcomes = {item["feedback_id"]: item for item in batch.get("results", [])}
    check("三条选择都有逐条结果", set(outcomes) == {101, 102, 103}, str(outcomes))

    if order == "intake-first":
        check("核收时三条均合法受理",
              outcomes[101]["outcome"] == "accepted" and outcomes[102]["outcome"] == "accepted"
              and outcomes[103]["outcome"] == "accepted", str(outcomes))
        status, acted = call("POST", "/api/feedback/101/actions", {"action": "撤回记录"})
        check("核收后撤回第一份", status == 200 and acted.get("ok") is True, str(acted)[:200])
    else:
        check("已撤回的第一份被拒核收", outcomes[101]["outcome"] == "rejected"
              and "撤回" in outcomes[101].get("reason", ""), str(outcomes[101]))

    check("第二份相反纠错生成凭据", outcomes[102]["outcome"] in ("accepted", "reused")
          and bool(outcomes[102].get("receipt_no")), str(outcomes[102]))
    check("另一台设备合法纠错生成凭据", outcomes[103]["outcome"] in ("accepted", "reused")
          and bool(outcomes[103].get("receipt_no")), str(outcomes[103]))
    receipt_b = outcomes[102]["receipt_no"]
    receipt_c = outcomes[103]["receipt_no"]

    # 批次失败重试（连续两次）：合法条目复用凭据。
    for attempt in (1, 2):
        status, retry = call("POST", f"/api/feedback/batches/{batch_no}/retry", {})
        check(f"第 {attempt} 次重试 200", status == 200 and retry.get("ok") is True, str(retry)[:200])
        retry_outcomes = {i["feedback_id"]: i for i in retry.get("results", [])}
        legal = [retry_outcomes[f] for f in (102, 103)]
        check(f"重试不新开凭据（第{attempt}次）",
              all(i["outcome"] == "reused" and i.get("receipt_no") in (receipt_b, receipt_c)
                  for i in legal), str(legal))

    status, replay = call("POST", "/api/feedback/batch-intake",
                          {"ids": [101, 102, 103], "batch_no": batch_no})
    check("同批次号重放幂等", status == 200 and replay.get("replayed") is True, str(replay)[:200])

    status, receipts = call("GET", "/api/feedback/receipts?batch_no=" + batch_no)
    check("批次凭据恰好三张（含先核收后撤回的 A）或两张",
          status == 200 and receipts["total"] in (2, 3), str(receipts.get("total")))
    check("每条凭据权重为 1", all(r.get("weight") == 1 for r in receipts["items"]),
          str([(r["receipt_no"], r.get("weight")) for r in receipts["items"]]))

    # 训练台账看实际标签。
    status, ledger = call("GET", f"/api/training/ledger?batch_no={batch_no}")
    check("训练台账读取成功", status == 200 and ledger.get("ok") is True, str(ledger)[:200])
    effective = {e["prediction_no"]: e for e in ledger.get("effective_labels", [])}
    check("病例 PRED-FAN-0701 唯一生效标签=联轴器不对中（第二份）",
          effective.get("PRED-FAN-0701", {}).get("label") == "联轴器不对中"
          and effective["PRED-FAN-0701"]["receipt_no"] == receipt_b, str(effective))
    check("病例 PRED-PMP-0702 生效标签=机械密封泄漏（另一台设备）",
          effective.get("PRED-PMP-0702", {}).get("label") == "机械密封泄漏"
          and effective["PRED-PMP-0702"]["receipt_no"] == receipt_c, str(effective))
    check("每个样本合计权重=1（重试未额外加权）",
          all(w["total_weight"] == 1.0 for w in ledger.get("weight_check", [])),
          str(ledger.get("weight_check")))
    fan_entries = [e for e in ledger["entries"] if e["prediction_no"] == "PRED-FAN-0701"]
    adopted = [e for e in fan_entries if e["adopted"]]
    check("同一病例台账中仅一条采纳", len(adopted) == 1
          and adopted[0]["receipt_no"] == receipt_b, str([(e["receipt_no"], e["adopted"]) for e in fan_entries]))

    # 通用训练样本列表（训练台账数据源）的实际标注。
    status, training = call("GET", "/api/training?size=200")
    trows = {t["样本编号"]: t for t in training.get("items", [])}
    check("训练样本 TRAIN-CASE-FAN-0701 实际标注已刷新",
          trows.get("TRAIN-CASE-FAN-0701", {}).get("标注类型") == "联轴器不对中"
          and trows["TRAIN-CASE-FAN-0701"].get("核收凭据号") == receipt_b,
          str(trows.get("TRAIN-CASE-FAN-0701"))[:200])
    check("训练样本 TRAIN-CASE-PMP-0702 实际标注已刷新",
          trows.get("TRAIN-CASE-PMP-0702", {}).get("标注类型") == "机械密封泄漏"
          and trows["TRAIN-CASE-PMP-0702"].get("核收凭据号") == receipt_c,
          str(trows.get("TRAIN-CASE-PMP-0702"))[:200])

    # 模型试算对照当前输出故障依据。
    status, trial_fan = call("GET", "/api/prediction/101/trial")
    check("风机病例试算 200", status == 200 and trial_fan.get("ok") is True, str(trial_fan)[:200])
    check("当前输出故障=轴承磨损", trial_fan["current"]["label"] == "轴承磨损",
          trial_fan["current"]["label"])
    check("试算结论被纠错改为 联轴器不对中", trial_fan["trial"]["label"] == "联轴器不对中"
          and trial_fan["changed"] is True, trial_fan["trial"]["label"])
    infl = {i["receipt_no"]: i for i in trial_fan["trial"]["influences"]}
    check("试算影响来自第二份凭据", receipt_b in infl
          and infl[receipt_b]["label"] == "联轴器不对中", str(infl))
    added = {e["rule_id"] for e in trial_fan["basis_diff"]["added_evidence"]}
    check("试算故障依据新增二倍频/轴向证据",
          {"RULE-2X-MISALIGN", "RULE-AXIAL-MISALIGN"} <= added, str(added))

    status, trial_pump = call("GET", "/api/prediction/102/trial")
    check("水泵病例当前=气蚀，试算=机械密封泄漏",
          trial_pump["current"]["label"] == "气蚀"
          and trial_pump["trial"]["label"] == "机械密封泄漏"
          and any(i["receipt_no"] == receipt_c for i in trial_pump["trial"]["influences"]),
          f"{trial_pump['current']['label']} -> {trial_pump['trial']['label']}")

    # 多选追溯：纠错时间逐条追到原预测。
    status, trace = call("POST", "/api/prediction/correction-trace",
                         {"prediction_ids": [101, 102]})
    check("多选追溯 200 且两条病例链", status == 200 and trace.get("total") == 2, str(trace)[:200])
    fan_chain = trace["chains"][0]["corrections"]
    ids_by_time = [c["feedback_id"] for c in fan_chain]
    check("追溯链按纠错时间升序（A→B→草稿）",
          ids_by_time.index(101) < ids_by_time.index(102) < ids_by_time.index(104),
          str(ids_by_time))
    check("每条纠错带凭据/状态信息",
          all("receipt_no" in c and "status" in c for c in fan_chain), str(fan_chain)[:200])

    # 草稿与无原预测纠错批量核收必须被拒，且不产生凭据、不影响试算。
    status, neg = call("POST", "/api/feedback/batch-intake",
                       {"ids": [104, 105], "batch_no": f"BATCH-GUARD-{order}"})
    neg_map = {i["feedback_id"]: i for i in neg["results"]}
    check("草稿纠错被拒", neg_map[104]["outcome"] == "rejected" and "草稿" in neg_map[104]["reason"],
          str(neg_map[104]))
    check("无原预测纠错被拒", neg_map[105]["outcome"] == "rejected" and "原预测" in neg_map[105]["reason"],
          str(neg_map[105]))
    status, trial_guard = call("GET", "/api/prediction/101/trial?batch_no=" + batch_no)
    check("正式轮次试算不受草稿/无预测纠错影响（影响仅来自生效凭据）",
          all(i["receipt_no"] in (receipt_b, receipt_c) for i in trial_guard["trial"]["influences"]),
          str(trial_guard["trial"]["influences"]))


def main() -> int:
    print(f"验收目标：{BASE}")
    status, health = call("GET", "/api/health")
    if status != 200:
        print(f"后端不可达：{status} {health}")
        return 2
    print("健康检查：", health)
    run_cycle("withdraw-first")
    run_cycle("intake-first")
    print(f"\n共 {CHECKS} 项断言，失败 {len(FAILS)} 项")
    if FAILS:
        print("\n失败明细：")
        for item in FAILS:
            print(" -", item)
        return 1
    print("全部验收断言通过 ✅")
    return 0


if __name__ == "__main__":
    sys.exit(main())

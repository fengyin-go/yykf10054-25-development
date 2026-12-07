"""故障试诊引擎：透明的规则评分 + 当轮核收标签样本支持。

线上当前模型（DIAG-v3.2）只使用粗粒度传感器特征；新一轮试算同时使用
频谱/轴向等全量特征，并把逐条核收凭据挑出的生效标签作为同输入训练样本
加入评分，因此可以直接回答「哪些纠错影响了诊断、依据发生了什么变化」。

引擎完全确定性、无第三方依赖，便于验收脚本反复核对。
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Callable

FAULT_LABELS = [
    "轴承磨损",
    "转子不平衡",
    "联轴器不对中",
    "气蚀",
    "机械密封泄漏",
    "基础松动",
    "传感器漂移",
]


@dataclass(frozen=True)
class EvidenceRule:
    rule_id: str
    fault: str
    feature: str
    op: str
    threshold: float
    weight: float
    text: str

    def matches(self, features: dict[str, Any]) -> tuple[bool, float]:
        raw = features.get(self.feature)
        if raw is None or raw == "":
            return False, 0.0
        try:
            value = float(raw)
        except (TypeError, ValueError):
            return False, 0.0
        ok = {
            ">=": value >= self.threshold,
            "<=": value <= self.threshold,
            ">": value > self.threshold,
            "<": value < self.threshold,
            "==": math.isclose(value, self.threshold, rel_tol=0.0, abs_tol=1e-9),
        }.get(self.op, False)
        return ok, value

    def render(self, value: float) -> str:
        return self.text.format(v=value, t=self.threshold)


# 在线模型 v3.2 实际使用的粗粒度规则（与病例里保存的当前故障依据同源）。
CURRENT_RULES: list[EvidenceRule] = [
    EvidenceRule("RULE-VIB-RMS", "轴承磨损", "振动RMS_mm_s", ">=", 7.0, 2.0,
                 "整体振动RMS {v} mm/s 达到报警阈值 {t} mm/s"),
    EvidenceRule("RULE-TEMP-BRG", "轴承磨损", "轴承温度_c", ">=", 75.0, 2.0,
                 "轴承温度 {v}℃ 超过关注阈值 {t}℃"),
    EvidenceRule("RULE-HF-ENV", "轴承磨损", "高频包络_g", ">=", 0.8, 3.0,
                 "高频包络能量 {v}g 超过轴承冲击关注值 {t}g"),
    EvidenceRule("RULE-PRESS-OUT", "气蚀", "出口压力_MPa", "<=", 0.35, 3.0,
                 "出口压力 {v} MPa 低于运行下限 {t} MPa"),
    EvidenceRule("RULE-PRESS-FLUCT", "气蚀", "压力波动_kPa", ">=", 40.0, 2.0,
                 "压力波动 {v} kPa 超过阈值 {t} kPa"),
    EvidenceRule("RULE-NOISE", "气蚀", "噪声_dB", ">=", 85.0, 1.0,
                 "运行噪声 {v} dB 偏高，符合气蚀噪声特征（阈值 {t} dB）"),
    EvidenceRule("RULE-LEAK", "机械密封泄漏", "泄漏量_L_min", ">=", 0.8, 3.0,
                 "密封泄漏量 {v} L/min 超过关注值 {t} L/min"),
    EvidenceRule("RULE-PRESS-LOW", "机械密封泄漏", "出口压力_MPa", "<=", 0.30, 2.0,
                 "出口压力 {v} MPa 明显偏低（≤ {t} MPa），疑似内漏"),
]

# 新一轮试算使用的全量规则：补充频谱与轴向证据。
TRIAL_RULES: list[EvidenceRule] = CURRENT_RULES + [
    EvidenceRule("RULE-2X-MISALIGN", "联轴器不对中", "二倍频幅值_mm_s", ">=", 5.0, 3.0,
                 "二倍频幅值 {v} mm/s ≥ {t} mm/s，呈现不对中 2× 频谱特征"),
    EvidenceRule("RULE-AXIAL-MISALIGN", "联轴器不对中", "轴向振动_mm_s", ">=", 4.0, 3.0,
                 "轴向振动 {v} mm/s ≥ {t} mm/s，轴向串动明显，支持不对中"),
    EvidenceRule("RULE-VIB-RMS-MA", "联轴器不对中", "振动RMS_mm_s", ">=", 7.0, 1.0,
                 "整体振动RMS {v} mm/s 同时偏高（阈值 {t}）"),
    EvidenceRule("RULE-1X-IMBAL", "转子不平衡", "一倍频幅值_mm_s", ">=", 4.0, 3.0,
                 "一倍频（工频）幅值 {v} mm/s ≥ {t} mm/s，工频分量主导支持不平衡"),
    EvidenceRule("RULE-VIB-RMS-IMB", "转子不平衡", "振动RMS_mm_s", ">=", 6.5, 2.0,
                 "整体振动RMS {v} mm/s 超过 {t} mm/s，与不平衡量级相符"),
    EvidenceRule("RULE-LOWF-LOOSE", "基础松动", "低频分量_mm_s", ">=", 4.5, 3.0,
                 "低频分量 {v} mm/s ≥ {t} mm/s，存在松动亚谐特征"),
    EvidenceRule("RULE-SENSOR-DRIFT", "传感器漂移", "传感器漂移量", ">=", 5.0, 3.0,
                 "传感器漂移量 {v} 超过 {t}，读数可信度不足"),
]

# 特征归一化尺度，用于核收样本与待诊输入的相似度。
FEATURE_SCALES: dict[str, float] = {
    "振动RMS_mm_s": 10.0,
    "高频包络_g": 2.0,
    "一倍频幅值_mm_s": 8.0,
    "二倍频幅值_mm_s": 10.0,
    "轴向振动_mm_s": 8.0,
    "轴承温度_c": 100.0,
    "电流_A": 200.0,
    "压力波动_kPa": 80.0,
    "出口压力_MPa": 0.8,
    "泄漏量_L_min": 3.0,
    "噪声_dB": 110.0,
    "低频分量_mm_s": 8.0,
    "传感器漂移量": 10.0,
}

PROTOTYPE_WEIGHT = 4.0


@dataclass
class EvidenceHit:
    rule_id: str
    fault: str
    text: str
    contribution: float
    value: float


@dataclass
class Influence:
    receipt_no: str
    feedback_no: str
    label: str
    similarity: float
    contribution: float
    batch_no: str
    adopted: bool = True


@dataclass
class DiagnosisResult:
    label: str
    confidence: float
    scores: dict[str, float]
    evidence: list[EvidenceHit] = field(default_factory=list)
    influences: list[Influence] = field(default_factory=list)
    rule_set: str = "trial"

    def to_dict(self) -> dict[str, Any]:
        return {
            "label": self.label,
            "confidence": self.confidence,
            "scores": {k: round(v, 3) for k, v in self.scores.items()},
            "basis": [hit.text for hit in self.evidence],
            "evidence_rules": [
                {"rule_id": h.rule_id, "fault": h.fault, "text": h.text,
                 "contribution": h.contribution, "value": h.value}
                for h in self.evidence
            ],
            "influences": [
                {
                    "receipt_no": i.receipt_no,
                    "feedback_no": i.feedback_no,
                    "label": i.label,
                    "similarity": round(i.similarity, 4),
                    "contribution": round(i.contribution, 3),
                    "batch_no": i.batch_no,
                    "adopted": i.adopted,
                }
                for i in self.influences
            ],
            "rule_set": self.rule_set,
        }


def evaluate_rules(
    features: dict[str, Any], rules: list[EvidenceRule]
) -> tuple[dict[str, float], list[EvidenceHit]]:
    scores = {fault: 0.0 for fault in FAULT_LABELS}
    hits: list[EvidenceHit] = []
    for rule in rules:
        ok, value = rule.matches(features)
        if not ok:
            continue
        scores[rule.fault] = scores.get(rule.fault, 0.0) + rule.weight
        hits.append(EvidenceHit(
            rule_id=rule.rule_id, fault=rule.fault,
            text=rule.render(value), contribution=rule.weight, value=value,
        ))
    return scores, hits


def feature_similarity(a: dict[str, Any], b: dict[str, Any]) -> float:
    """对共有数值特征做归一化径向相似度；完全相同的病例输入为 1。"""
    keys = [k for k in a if k in b]
    if not keys:
        return 0.0
    total = 0.0
    used = 0
    for key in keys:
        try:
            va, vb = float(a[key]), float(b[key])
        except (TypeError, ValueError):
            continue
        scale = FEATURE_SCALES.get(key, max(abs(va), abs(vb), 1.0))
        distance = abs(va - vb) / scale
        total += max(0.0, 1.0 - distance)
        used += 1
    return total / used if used else 0.0


def _softmax_confidence(scores: dict[str, float], temperature: float = 3.0) -> float:
    if not scores:
        return 0.0
    values = list(scores.values())
    top = max(values)
    exps = [math.exp((s - top) / temperature) for s in values]
    winner = max(range(len(values)), key=lambda i: scores[list(scores)[i]])
    return round(exps[winner] / sum(exps), 3)


def diagnose_current(features: dict[str, Any]) -> DiagnosisResult:
    """复算当前在线模型的粗粒度输出。"""
    scores, hits = evaluate_rules(features, CURRENT_RULES)
    label = max(FAULT_LABELS, key=lambda fault: scores.get(fault, 0.0))
    return DiagnosisResult(
        label=label,
        confidence=_softmax_confidence(scores),
        scores=scores,
        evidence=hits,
        rule_set="current-v3.2",
    )


def diagnose_trial(
    features: dict[str, Any],
    correction_samples: list[dict[str, Any]] | None = None,
) -> DiagnosisResult:
    """新一轮试算：全量规则评分 + 当轮生效核收标签样本支持。

    correction_samples 每项形如：
    {receipt_no, feedback_no, label, batch_no, weight, input}
    每条凭据恰好贡献一次（重试复用同一凭据，不重复加权）。
    """
    scores, hits = evaluate_rules(features, TRIAL_RULES)
    influences: list[Influence] = []
    for sample in correction_samples or []:
        label = sample.get("label")
        if label not in FAULT_LABELS:
            # 允许场景外标签：动态加入评分表。
            scores.setdefault(label, 0.0)
        weight = float(sample.get("weight", 1) or 1)
        similarity = feature_similarity(features, sample.get("input") or {})
        contribution = PROTOTYPE_WEIGHT * weight * similarity
        scores[label] = scores.get(label, 0.0) + contribution
        if contribution > 0:
            influences.append(Influence(
                receipt_no=sample.get("receipt_no", ""),
                feedback_no=sample.get("feedback_no", ""),
                label=label,
                similarity=similarity,
                contribution=contribution,
                batch_no=sample.get("batch_no", ""),
                adopted=bool(sample.get("adopted", True)),
            ))
    label = max(FAULT_LABELS + [s.get("label") for s in (correction_samples or [])],
                key=lambda fault: scores.get(fault, 0.0))
    return DiagnosisResult(
        label=label,
        confidence=_softmax_confidence(scores),
        scores=scores,
        evidence=hits,
        influences=sorted(influences, key=lambda i: i.contribution, reverse=True),
        rule_set="trial-full-spectrum+receipts",
    )


def compare_diagnosis(
    prediction: dict[str, Any],
    effective_samples: list[dict[str, Any]],
) -> dict[str, Any]:
    """对同一病例输入做「当前输出 vs 新一轮试算」对照。"""
    features = prediction.get("输入特征") or {}
    current_engine = diagnose_current(features)
    trial = diagnose_trial(features, effective_samples)
    stored_basis = prediction.get("故障依据")
    current_basis = list(stored_basis) if isinstance(stored_basis, list) and stored_basis else current_engine.to_dict()["basis"]
    current_label = str(prediction.get("预测故障") or current_engine.label)
    return {
        "prediction_id": prediction.get("id"),
        "prediction_no": prediction.get("预测编号"),
        "device_no": prediction.get("设备编号"),
        "input": features,
        "current": {
            "label": current_label,
            "confidence": _parse_confidence(prediction.get("置信度值"), current_engine.confidence),
            "basis": current_basis,
            "engine_label": current_engine.label,
            "engine_scores": {k: round(v, 3) for k, v in current_engine.scores.items()},
            "evidence_rules": [
                {"rule_id": h.rule_id, "fault": h.fault, "text": h.text}
                for h in current_engine.evidence
            ],
            "model_version": prediction.get("模型版本", "DIAG-v3.2"),
        },
        "trial": trial.to_dict(),
        "changed": current_label != trial.label,
        "basis_diff": _basis_diff(
            [h.rule_id for h in current_engine.evidence],
            [h.rule_id for h in trial.evidence],
            current_engine.evidence,
            trial.evidence,
        ),
    }


def _parse_confidence(value: Any, fallback: float) -> float:
    try:
        return float(str(value).replace("%", "")) / (100.0 if "%" in str(value) else 1.0)
    except (TypeError, ValueError):
        return fallback


def _basis_diff(
    current_rule_ids: list[str],
    trial_rule_ids: list[str],
    current_hits: list[EvidenceHit],
    trial_hits: list[EvidenceHit],
) -> dict[str, list[dict[str, str]]]:
    current_set = set(current_rule_ids)
    trial_set = set(trial_rule_ids)
    text_by_rule = {h.rule_id: h.text for h in trial_hits}
    current_text_by_rule = {h.rule_id: h.text for h in current_hits}
    added = [
        {"rule_id": rid, "text": text_by_rule.get(rid, rid)}
        for rid in trial_rule_ids if rid not in current_set
    ]
    removed = [
        {"rule_id": rid, "text": current_text_by_rule.get(rid, rid)}
        for rid in current_rule_ids if rid not in trial_set
    ]
    return {"added_evidence": added, "removed_evidence": removed}

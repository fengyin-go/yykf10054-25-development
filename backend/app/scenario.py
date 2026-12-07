"""批量核收纠错端到端场景的真实样本数据。

场景主线（与验收脚本一一对应）：

* 病例 PRED-FAN-0701（1号离心引风机 FAN-1001）的当前模型输出为
  「轴承磨损」，同一条错误预测收到两条相互相反的已确认纠错：
  - FB-20261201-01（第一份，纠正时间较早）：转子不平衡 —— 处理过程中被撤回；
  - FB-20261204-02（第二份，纠正时间较晚）：联轴器不对中 —— 最终唯一生效标签。
* 另一台设备 PMP-2002（2号循环水泵）的病例 PRED-PMP-0702 当前输出「气蚀」，
  合法纠错 FB-20261205-03 给出「机械密封泄漏」。
* 负向样本：FB-20261206-04 是草稿纠错；FB-20261206-05 已确认但没有原预测关联。
  二者都不能进入新一轮训练试算。

所有业务编码稳定，ensure_scenario 只补缺；reset_scenario 把场景恢复到初始状态，
便于验收脚本反复执行且不会因重试产生重复凭据或额外权重。
"""
from __future__ import annotations

from typing import Any

from app.store import store

SCENARIO_OPERATOR = "训练员·林训"

# 病例输入特征：键名同时是试诊引擎的规则字段。
FAN_INPUT: dict[str, float] = {
    "振动RMS_mm_s": 7.6,
    "高频包络_g": 0.92,
    "一倍频幅值_mm_s": 2.1,
    "二倍频幅值_mm_s": 6.8,
    "轴向振动_mm_s": 5.4,
    "轴承温度_c": 78.5,
    "电流_A": 142.0,
}

PUMP_INPUT: dict[str, float] = {
    "振动RMS_mm_s": 5.9,
    "高频包络_g": 0.31,
    "压力波动_kPa": 46.0,
    "出口压力_MPa": 0.28,
    "泄漏量_L_min": 1.2,
    "轴承温度_c": 61.0,
    "噪声_dB": 88.0,
}

SCENARIO_DEVICE_ROWS: list[dict[str, Any]] = [
    {
        "id": 101,
        "status": "已确认",
        "pending": False,
        "abnormal": False,
        "设备编号": "FAN-1001",
        "设备名称": "1号离心引风机",
        "设备类型": "离心风机",
        "安装日期": "2025-03-12",
        "负责人": "周建国",
        "附注": "批量核收场景：冲突纠错病例所在设备",
        "场景标记": "correction-flow",
    },
    {
        "id": 102,
        "status": "已确认",
        "pending": False,
        "abnormal": False,
        "设备编号": "PMP-2002",
        "设备名称": "2号循环水泵",
        "设备类型": "离心泵",
        "安装日期": "2024-11-08",
        "负责人": "陈海峰",
        "附注": "批量核收场景：另一台设备的合法纠错",
        "场景标记": "correction-flow",
    },
]

SCENARIO_PREDICTION_ROWS: list[dict[str, Any]] = [
    {
        "id": 101,
        "status": "已确认",
        "pending": False,
        "abnormal": False,
        "预测编号": "PRED-FAN-0701",
        "设备编号": "FAN-1001",
        "预测故障": "轴承磨损",
        "置信度值": "0.63",
        "负责人": "诊断模型 DIAG-v3.2",
        "附注": "粗粒度在线模型依据整体振动与温度给出轴承磨损，缺少频谱/轴向证据",
        "模型版本": "DIAG-v3.2",
        "病例名称": "1号引风机振动超限病例",
        "输入特征": FAN_INPUT,
        "故障依据": [
            "整体振动RMS 7.6 mm/s 超过报警阈值 7.1 mm/s（规则 RULE-VIB-RMS）",
            "驱动端轴承温度 78.5℃ 高于关注阈值 75℃（规则 RULE-TEMP-BRG）",
            "高频包络能量 0.92g 偏高，粗粒度模型将冲击特征归因于轴承磨损",
        ],
        "场景标记": "correction-flow",
    },
    {
        "id": 102,
        "status": "已确认",
        "pending": False,
        "abnormal": False,
        "预测编号": "PRED-PMP-0702",
        "设备编号": "PMP-2002",
        "预测故障": "气蚀",
        "置信度值": "0.58",
        "负责人": "诊断模型 DIAG-v3.2",
        "附注": "出口压力低伴压力波动与噪声，在线模型判为气蚀；现场存在密封泄漏",
        "模型版本": "DIAG-v3.2",
        "病例名称": "2号循环水泵压力异常病例",
        "输入特征": PUMP_INPUT,
        "故障依据": [
            "出口压力 0.28 MPa 低于运行下限 0.35 MPa（规则 RULE-PRESS-OUT）",
            "压力波动 46 kPa 超过 40 kPa（规则 RULE-PRESS-FLUCT）",
            "运行噪声 88 dB 偏高，符合气蚀噪声特征（规则 RULE-NOISE）",
        ],
        "场景标记": "correction-flow",
    },
]

SCENARIO_FEEDBACK_ROWS: list[dict[str, Any]] = [
    {
        "id": 101,
        "status": "已确认",
        "pending": False,
        "abnormal": False,
        "纠错编号": "FB-20261201-01",
        "错误预测": "PRED-FAN-0701",
        "正确故障": "转子不平衡",
        "纠正时间": "2026-12-01 09:12",
        "负责人": "李工程师",
        "附注": "第一份相反纠错：认为一倍频工频分量主导，应为转子不平衡；处理过程中撤回",
        "原预测id": 101,
        "原预测编号": "PRED-FAN-0701",
        "设备编号": "FAN-1001",
        "纠错说明": "停机检查见叶轮积灰不均，初步判为转子不平衡（后被复测推翻并撤回）",
        "场景标记": "correction-flow",
    },
    {
        "id": 102,
        "status": "已确认",
        "pending": False,
        "abnormal": False,
        "纠错编号": "FB-20261204-02",
        "错误预测": "PRED-FAN-0701",
        "正确故障": "联轴器不对中",
        "纠正时间": "2026-12-04 16:40",
        "负责人": "王工程师",
        "附注": "第二份相反纠错：二倍频与轴向振动突出，激光对中复测确认联轴器不对中",
        "原预测id": 101,
        "原预测编号": "PRED-FAN-0701",
        "设备编号": "FAN-1001",
        "纠错说明": "二倍频幅值 6.8 mm/s、轴向 5.4 mm/s，对中偏差 0.42mm，判定联轴器不对中",
        "场景标记": "correction-flow",
    },
    {
        "id": 103,
        "status": "已确认",
        "pending": False,
        "abnormal": False,
        "纠错编号": "FB-20261205-03",
        "错误预测": "PRED-PMP-0702",
        "正确故障": "机械密封泄漏",
        "纠正时间": "2026-12-05 10:05",
        "负责人": "赵工程师",
        "附注": "另一台设备 PMP-2002 的合法纠错：拆检发现机械密封磨损泄漏",
        "原预测id": 102,
        "原预测编号": "PRED-PMP-0702",
        "设备编号": "PMP-2002",
        "纠错说明": "机械密封滴漏 1.2 L/min，出口压力下降由内漏造成，而非气蚀",
        "场景标记": "correction-flow",
    },
    {
        "id": 104,
        "status": "草稿",
        "pending": True,
        "abnormal": False,
        "纠错编号": "FB-20261206-04",
        "错误预测": "PRED-FAN-0701",
        "正确故障": "基础松动",
        "纠正时间": "2026-12-06 11:20",
        "负责人": "孙见习",
        "附注": "草稿纠错，尚未提交确认：按规则不能核收、不能影响新一轮试算",
        "原预测id": 101,
        "原预测编号": "PRED-FAN-0701",
        "设备编号": "FAN-1001",
        "纠错说明": "现场初步怀疑地脚螺栓松动，记录未走完确认流程",
        "场景标记": "correction-flow",
    },
    {
        "id": 105,
        "status": "已确认",
        "pending": False,
        "abnormal": False,
        "纠错编号": "FB-20261206-05",
        "错误预测": "现场口述预测（未登记编号）",
        "正确故障": "传感器漂移",
        "纠正时间": "2026-12-06 15:02",
        "负责人": "周工程师",
        "附注": "已确认但找不到对应原预测：无原预测的纠错不能进入训练试算",
        "原预测id": None,
        "原预测编号": "",
        "设备编号": "",
        "纠错说明": "电话反馈的历史判断，系统中无匹配预测病例",
        "场景标记": "correction-flow",
    },
]

# 训练样本与病例一一对应；初始标注沿用在线模型的旧标签，
# 批量核收后由逐条凭据挑出的实际生效标签刷新。
SCENARIO_TRAINING_ROWS: list[dict[str, Any]] = [
    {
        "id": 101,
        "status": "已确认",
        "pending": False,
        "abnormal": False,
        "样本编号": "TRAIN-CASE-FAN-0701",
        "故障现象": "1号离心引风机：振动RMS 7.6mm/s、二倍频6.8、轴向5.4、高频包络0.92g、轴承温78.5℃",
        "标注类型": "轴承磨损",
        "标注人员": "DIAG-v3.2 初标",
        "负责人": "训练组",
        "附注": "场景病例 PRED-FAN-0701 的同输入训练样本；等待核收凭据确定当轮生效标签",
        "原预测id": 101,
        "原预测编号": "PRED-FAN-0701",
        "设备编号": "FAN-1001",
        "样本权重": 1,
        "场景标记": "correction-flow",
    },
    {
        "id": 102,
        "status": "已确认",
        "pending": False,
        "abnormal": False,
        "样本编号": "TRAIN-CASE-PMP-0702",
        "故障现象": "2号循环水泵：振动RMS 5.9mm/s、出口压力0.28MPa、压力波动46kPa、泄漏1.2L/min、噪声88dB",
        "标注类型": "气蚀",
        "标注人员": "DIAG-v3.2 初标",
        "负责人": "训练组",
        "附注": "场景病例 PRED-PMP-0702 的同输入训练样本；等待核收凭据确定当轮生效标签",
        "原预测id": 102,
        "原预测编号": "PRED-PMP-0702",
        "设备编号": "PMP-2002",
        "样本权重": 1,
        "场景标记": "correction-flow",
    },
]

_SCENARIO_BLOBS: dict[str, list[dict[str, Any]]] = {
    "device": SCENARIO_DEVICE_ROWS,
    "prediction": SCENARIO_PREDICTION_ROWS,
    "feedback": SCENARIO_FEEDBACK_ROWS,
    "training": SCENARIO_TRAINING_ROWS,
}

# 重置时需要恢复初始状态的流程字段。
_WORKFLOW_FIELDS = [
    "核收状态",
    "核收凭据号",
    "核收批次",
    "核收时间",
    "生效标签",
    "采纳规则",
    "样本权重",
]


def _business_key(module: str, row: dict[str, Any]) -> str:
    key_field = {
        "device": "设备编号",
        "prediction": "预测编号",
        "feedback": "纠错编号",
        "training": "样本编号",
    }[module]
    return str(row.get(key_field) or "")


def ensure_scenario() -> None:
    """幂等补入场景数据；已存在的业务编码不覆盖（保留流程推进后的状态）。"""
    for module, canonical_rows in _SCENARIO_BLOBS.items():
        with store.edit(module) as rows:
            existing_keys = {_business_key(module, row) for row in rows}
            max_id = max((int(row.get("id", 0)) for row in rows), default=0)
            for canonical in canonical_rows:
                key = _business_key(module, canonical)
                if key and key in existing_keys:
                    continue
                row = dict(canonical)
                if int(row.get("id", 0)) <= max_id:
                    max_id += 1
                    row["id"] = max_id
                rows.append(row)
                existing_keys.add(key)
                max_id = max(max_id, int(row["id"]))


def reset_scenario() -> dict[str, int]:
    """把纠错场景恢复到验收初始态：清批次/凭据，还原纠错与训练样本。

    这是验收脚本反复执行的确定性入口；幂等且不会留下重复凭据。
    """
    ensure_scenario()
    counts: dict[str, int] = {}
    for module, canonical_rows in _SCENARIO_BLOBS.items():
        canonical_by_key = {_business_key(module, row): row for row in canonical_rows}
        with store.edit(module) as rows:
            for index, row in enumerate(rows):
                key = _business_key(module, row)
                canonical = canonical_by_key.get(key)
                if canonical is None:
                    # 清掉流程写到场景行上的核收字段（若该行曾被关联）。
                    for field in _WORKFLOW_FIELDS:
                        row.pop(field, None)
                    continue
                restored = dict(canonical)
                row.clear()
                row.update(restored)
            counts[module] = len(rows)
    for module in ("feedback_batch", "feedback_receipt"):
        with store.edit(module) as rows:
            rows.clear()
        counts[module] = 0
    return counts

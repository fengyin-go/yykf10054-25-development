# 故障诊断台

本地分类模型根据设备运行参数和历史检修记录判断故障类型，展示判断依据并将低置信度预测交给人工研判。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 设备台账 | `device` | 设备 | 设备编号、设备名称、设备类型 |
| 运行参数 | `parameter` | 参数 | 参数编号、参数名称、当前数值 |
| 诊断模型 | `model` | 模型 | 模型版本、训练日期、准确率值 |
| 诊断预测 | `prediction` | 预测 | 预测编号、设备编号、预测故障 |
| 人工研判 | `review` | 研判 | 研判编号、原预测项、研判意见 |
| 维修记录 | `repair_log` | 维修记录 | 记录编号、故障类型、报修时间 |
| 传感器校准 | `sensor` | 传感器 | 传感器编号、安装位置、校准日期 |
| 趋势分析 | `trend` | 趋势 | 趋势编号、参数编号、变化方向 |
| 振动监测 | `vibration` | 振动 | 监测编号、振动频率、振幅数值 |
| 温度热像 | `thermal` | 温度 | 热像编号、最高温度、异常区域 |
| 润滑油分析 | `lubrication` | 润滑油 | 油样编号、采样日期、粘度数值 |
| 部件关联 | `component` | 部件 | 部件编号、部件名称、适用设备 |
| 训练样本 | `training` | 样本 | 样本编号、故障现象、标注类型 |
| 纠错记录 | `feedback` | 纠错 | 纠错编号、错误预测、正确故障 |
| 停机记录 | `downtime` | 停机 | 停机编号、设备编号、停机时长 |
| 诊断规则 | `rule` | 规则 | 规则编号、规则条件、故障类型 |
| 告警策略 | `alarm` | 告警 | 策略编号、告警级别、通知方式 |
| 检修计划 | `plan` | 计划 | 计划编号、设备编号、计划日期 |
| 可靠性指标 | `mtbf` | 可靠性 | 指标编号、MTBF值、MTTR值 |
| 诊断审计 | `audit` | 审计 | 审计编号、诊断时间、模型版本 |

## 批量核收纠错流程（跨模块）

纠错记录支持把多条「已确认」人工纠错批量送交训练人员：

1. **纠错记录页（`/feedback`）**：勾选多条纠错 → 「批量核收纠错」→ 弹窗内可逐条核对，
   处理过程中也可对某条执行「撤回该纠错」→ 确认后每条合法纠错生成一张**逐条纠错核收凭据**
   （`RCV-...`），页面下方「批次与凭据」面板可查看批次、凭据并对失败批次幂等重试。
2. **诊断预测页（`/prediction`，即病例列表）**：多选病例 → 「纠错时间追溯」按纠错时间
   升序逐条追到原预测及凭据状态；每行还有「模型试算」，多选可批量试算。
3. **训练样本页（`/training`）**：「查看训练台账」展示每条凭据挑出的当轮实际生效标签、
   权重与同输入模型试算对照（当前输出故障依据 vs 新一轮试算依据、影响凭据）。

业务不变量（由 `app/services/correction_flow.py` 与 `app/domain/diagnosis.py` 保证）：

- 草稿、待确认、已撤回、缺少原预测病例的纠错一律不得核收，也不进入新一轮试算；
- 同一病例同一核收轮次只采纳一个人工故障标签；两条相反纠错按纠错时间取最新有效凭据，
  较早者标记「冲突落选」；来源纠错事后撤回时凭据联动失效并重新裁决；
- 同一纠错全局只有一张有效凭据，批次重试/同批次号重放只复用凭据，样本权重恒为 1，
  不会因重试对同一样本额外加权。

内置端到端场景（启动时幂等补齐，可用 `POST /api/scenario/reset` 复位）：

| 病例 | 设备 | 当前输出 | 相反纠错 | 最终生效标签 |
| --- | --- | --- | --- | --- |
| `PRED-FAN-0701` | `FAN-1001` 1号离心引风机 | 轴承磨损 | `FB-20261201-01` 转子不平衡（第一份，撤回）/ `FB-20261204-02` 联轴器不对中 | 联轴器不对中 |
| `PRED-PMP-0702` | `PMP-2002` 2号循环水泵 | 气蚀 | `FB-20261205-03` 机械密封泄漏（另一台设备） | 机械密封泄漏 |

负向样本：`FB-20261206-04`（草稿）、`FB-20261206-05`（已确认但无原预测）。

主要接口（路由在 `app/routers/workflow.py`，先于通用资源路由注册）：

| 方法与路径 | 作用 |
| --- | --- |
| `POST /api/feedback/batch-intake` | 批量核收，body `{ids, batch_no?, operator?}`；返回批次、逐条结果与凭据 |
| `POST /api/feedback/batches/{batch_no}/retry` | 批次失败重试，已核收条目复用凭据 |
| `GET /api/feedback/batches`、`GET /api/feedback/receipts` | 批次与逐条凭据台账 |
| `GET /api/training/ledger?batch_no=` | 训练台账：生效标签、权重校验、试算对照、护栏清单 |
| `POST /api/training/ledger/refresh` | 按最新撤回状态重新裁决并写回训练样本标注 |
| `POST /api/prediction/correction-trace` | 多选病例按纠错时间追溯原预测链 |
| `GET /api/prediction/{id或编号}/trial`、`POST /api/diagnosis/trial-batch` | 同输入模型试算与当前依据对照 |
| `POST /api/scenario/reset` | 复位端到端演示场景 |

验收与测试：

```bash
cd backend
.venv/bin/python -m pytest tests/ -q          # 含 test_correction_flow.py 全主线断言
.venv/bin/python scripts/verify_correction_flow.py   # 服务启动后的 66 项 HTTP 断言
```

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

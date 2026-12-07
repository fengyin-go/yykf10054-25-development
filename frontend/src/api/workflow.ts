/** 批量核收纠错流程接口：批次、逐条凭据、训练台账、追溯与模型试算。 */
import { request } from './client'

export type ItemOutcome = 'accepted' | 'reused' | 'rejected' | 'error'

export interface BatchItemResult {
  feedback_id: number
  feedback_no?: string | null
  outcome: ItemOutcome
  receipt_id?: number | null
  receipt_no?: string | null
  label?: string | null
  prediction_no?: string | null
  reason: string
}

export interface EffectiveLabel {
  prediction_id: number
  prediction_no: string
  device_no: string
  label: string
  receipt_no: string
  feedback_no: string
  corrected_at: string
  weight: number
  sample_no: string
}

export interface CorrectionBatch {
  id: number
  batch_no: string
  status: string
  round?: string
  operator?: string
  remark?: string
  ids: number[]
  items: BatchItemResult[]
  created_at: string
  updated_at: string
  counts?: { accepted: number; reused: number; rejected: number; error: number }
  effective_labels?: EffectiveLabel[]
  materialized_at?: string
}

export interface Receipt {
  id: number
  receipt_no: string
  batch_no: string
  batch_id: number
  feedback_id: number
  feedback_no: string
  prediction_id: number
  prediction_no: string
  device_no: string
  label: string
  corrected_at: string
  operator: string
  accepted_at: string
  weight: number
  state: string
  adoption_state: string
  adoption_reason: string
  input_snapshot?: Record<string, number>
  withdrawn_at?: string
}

export interface BatchIntakeResult {
  ok: boolean
  message: string
  replayed?: boolean
  retried?: boolean
  batch: CorrectionBatch
  results: BatchItemResult[]
  receipts: Receipt[]
  legal_receipt_count?: number
}

export interface Guardrail {
  feedback_id: number
  feedback_no: string
  status: string
  label: string
  corrected_at: string
  reason: string
}

export interface EvidenceRule {
  rule_id: string
  fault: string
  text: string
  contribution?: number
  value?: number
}

export interface Influence {
  receipt_no: string
  feedback_no: string
  label: string
  similarity: number
  contribution: number
  batch_no: string
  adopted: boolean
}

export interface TrialResult {
  label: string
  confidence: number
  scores: Record<string, number>
  basis: string[]
  evidence_rules: EvidenceRule[]
  influences: Influence[]
  rule_set: string
}

export interface TrialCompare {
  prediction_id: number
  prediction_no: string
  device_no: string
  input: Record<string, number>
  current: {
    label: string
    confidence: number
    basis: string[]
    engine_label: string
    engine_scores: Record<string, number>
    evidence_rules: EvidenceRule[]
    model_version: string
  }
  trial: TrialResult
  changed: boolean
  basis_diff: { added_evidence: EvidenceRule[]; removed_evidence: EvidenceRule[] }
  batch_no?: string | null
  use_corrections?: boolean
  guardrails?: Guardrail[]
}

export interface LedgerEntry {
  receipt_no: string
  receipt_id: number
  batch_no: string
  feedback_id: number
  feedback_no: string
  feedback_status: string
  prediction_id: number
  prediction_no: string
  device_no: string
  corrected_at: string
  receipt_label: string
  operator: string
  accepted_at: string
  weight: number
  adopted: boolean
  decision_state: string
  decision_reason: string
  input: Record<string, number>
  sample_no: string
  trial_compare?: TrialCompare
}

export interface TrainingLedger {
  ok: boolean
  message?: string
  batch: CorrectionBatch | null
  entries: LedgerEntry[]
  effective_labels: EffectiveLabel[]
  weight_check: { prediction_no: string; receipt_count: number; total_weight: number }[]
  guardrails: Guardrail[]
}

export interface TraceCorrection {
  feedback_id: number
  feedback_no: string
  label: string
  corrected_at: string
  time_sort: string
  operator: string
  status: string
  abnormal: boolean
  note?: string
  receipt_no?: string | null
  receipt_state?: string | null
  adoption_state?: string | null
}

export interface TraceChain {
  prediction_id: number
  prediction_no: string
  device_no: string
  predicted_fault: string
  predicted_confidence: string
  diagnosis_basis: string[]
  input: Record<string, number>
  corrections: TraceCorrection[]
  trace_hint: string
}

async function parseJson<T>(response: Response): Promise<T> {
  const payload = (await response.json()) as T & { detail?: string }
  if (!response.ok) {
    throw new Error((payload as { detail?: string }).detail || `接口返回 ${response.status}`)
  }
  return payload
}

export async function batchIntake(payload: {
  ids: number[]
  batch_no?: string
  operator?: string
  remark?: string
}): Promise<BatchIntakeResult> {
  const response = await request('/api/feedback/batch-intake', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
  return parseJson<BatchIntakeResult>(response)
}

export async function retryBatch(batchNo: string): Promise<BatchIntakeResult> {
  const response = await request(`/api/feedback/batches/${encodeURIComponent(batchNo)}/retry`, {
    method: 'POST',
    body: JSON.stringify({}),
  })
  return parseJson<BatchIntakeResult>(response)
}

export async function listBatches(): Promise<{ items: CorrectionBatch[]; total: number }> {
  const response = await request('/api/feedback/batches')
  return parseJson(response)
}

export async function listReceipts(batchNo?: string): Promise<{ items: Receipt[]; total: number }> {
  const query = batchNo ? `?batch_no=${encodeURIComponent(batchNo)}` : ''
  const response = await request(`/api/feedback/receipts${query}`)
  return parseJson(response)
}

export async function getTrainingLedger(batchNo?: string): Promise<TrainingLedger> {
  const query = batchNo ? `?batch_no=${encodeURIComponent(batchNo)}` : ''
  const response = await request(`/api/training/ledger${query}`)
  return parseJson<TrainingLedger>(response)
}

export async function refreshLedger(batchNo?: string): Promise<{ ok: boolean; batch_no: string | null }> {
  const response = await request('/api/training/ledger/refresh', {
    method: 'POST',
    body: JSON.stringify({ batch_no: batchNo ?? null }),
  })
  return parseJson(response)
}

export async function correctionTrace(predictionIds: Array<number | string>): Promise<{
  ok: boolean
  chains: TraceChain[]
  total: number
}> {
  const response = await request('/api/prediction/correction-trace', {
    method: 'POST',
    body: JSON.stringify({ prediction_ids: predictionIds }),
  })
  return parseJson(response)
}

export async function trialBatch(predictionIds: Array<number | string>): Promise<{
  ok: boolean
  items: TrialCompare[]
  total: number
}> {
  const response = await request('/api/diagnosis/trial-batch', {
    method: 'POST',
    body: JSON.stringify({ prediction_ids: predictionIds }),
  })
  return parseJson(response)
}

export async function resetScenario(): Promise<{ ok: boolean; message: string }> {
  const response = await request('/api/scenario/reset', { method: 'POST' })
  return parseJson(response)
}

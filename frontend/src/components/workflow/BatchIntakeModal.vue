<template>
  <div class="modal-backdrop" data-testid="batch-modal" @click.self="emit('close')">
    <form class="modal modal-wide" @submit.prevent="submit">
      <h3>批量核收纠错</h3>
      <p class="modal-hint">
        已选 {{ rows.length }} 条纠错。核收只受理「已确认」且能关联到原预测病例的记录；
        每条合法纠错生成一张逐条纠错核收凭据，训练人员凭凭据办理采纳。
        核对过程中若发现某条纠错有误，可直接在下表「撤回该纠错」；
        草稿、已撤回、无原预测的条目会被逐条驳回，不进入训练试算。
      </p>

      <label class="create-field operator-field">
        <span>核收训练人员</span>
        <input v-model="operator" data-testid="batch-operator" placeholder="训练员·林训" />
      </label>

      <div class="batch-selected" data-testid="batch-selected-list">
        <table class="data-table compact">
          <thead>
            <tr>
              <th>纠错编号</th><th>纠正时间</th><th>原预测/病例</th><th>正确故障</th><th>当前状态</th><th>处理</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in rows" :key="String(row.id)" :data-testid="`batch-select-row-${row.id}`">
              <td>{{ row['纠错编号'] }}</td>
              <td>{{ row['纠正时间'] }}</td>
              <td>{{ row['原预测编号'] || row['错误预测'] || '—' }}</td>
              <td><strong>{{ row['正确故障'] }}</strong></td>
              <td>
                <span class="status-badge" :data-status="String(row.status)">{{ row.status }}</span>
              </td>
              <td>
                <button
                  v-if="row.status === '已确认'"
                  class="link danger-link"
                  type="button"
                  :data-testid="`batch-withdraw-${row.id}`"
                  :disabled="withdrawingId === Number(row.id)"
                  @click="withdrawRow(row)"
                >
                  {{ withdrawingId === Number(row.id) ? '撤回中…' : '撤回该纠错' }}
                </button>
                <span v-else class="muted">—</span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <p v-if="errorMessage" class="error-text" role="alert">{{ errorMessage }}</p>

      <div v-if="result" class="batch-result" data-testid="batch-result">
        <h4>{{ result.message }}</h4>
        <ul class="outcome-list">
          <li
            v-for="item in result.results"
            :key="item.feedback_id"
            :data-testid="`batch-item-${item.feedback_id}`"
            :class="['outcome-item', item.outcome]"
          >
            <span class="outcome-icon">{{ outcomeIcon(item.outcome) }}</span>
            <div class="outcome-body">
              <p class="outcome-title">
                纠错 {{ item.feedback_no || item.feedback_id }}
                <span class="outcome-state" :data-outcome="item.outcome">{{ outcomeLabel(item.outcome) }}</span>
                <code v-if="item.receipt_no" class="receipt-no" :data-testid="`receipt-chip-${item.receipt_no}`">
                  {{ item.receipt_no }}
                </code>
              </p>
              <p class="outcome-reason">{{ item.reason }}</p>
            </div>
          </li>
        </ul>
        <div v-if="result.receipts.length" class="receipt-list">
          <p class="influence-title">本次逐条纠错核收凭据（训练台账据此挑生效标签，权重各为 1）：</p>
          <div v-for="receipt in result.receipts" :key="receipt.id" class="receipt-card">
            <code>{{ receipt.receipt_no }}</code>
            <span>{{ receipt.feedback_no }} → 病例 {{ receipt.prediction_no }} · 标签「{{ receipt.label }}」</span>
            <span class="receipt-meta">{{ receipt.operator }} · {{ receipt.accepted_at }}</span>
          </div>
        </div>
      </div>

      <div class="page-actions modal-actions">
        <button class="btn" type="button" data-testid="batch-cancel" @click="emit('close')">
          {{ result ? '关闭' : '取消' }}
        </button>
        <button
          v-if="!result"
          class="btn primary"
          data-testid="batch-confirm"
          type="submit"
          :disabled="submitting"
        >
          {{ submitting ? '核收处理中…' : `确认批量核收 ${rows.length} 条` }}
        </button>
        <button v-else class="btn primary" type="button" data-testid="batch-done" @click="finish">
          完成并刷新列表
        </button>
      </div>
    </form>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'

import { runAction as applyAction } from '@/api/backend-service'
import { batchIntake, type BatchIntakeResult, type BatchItemResult } from '@/api/workflow'
import type { EntryRow } from '@/data/types'

const props = defineProps<{ rows: EntryRow[] }>()
const emit = defineEmits<{
  (event: 'close'): void
  (event: 'completed'): void
}>()

// 每次打开弹窗生成一个批次号；提交失败后重试复用同一批次号，
// 后端按批次号/纠错凭据幂等，不会重复核收加权。
const batchNo = `BATCH-UI-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 6)}`
const operator = ref('训练员·林训')
const submitting = ref(false)
const withdrawingId = ref<number | null>(null)
const errorMessage = ref('')
const result = ref<BatchIntakeResult | null>(null)

async function withdrawRow(row: EntryRow) {
  withdrawingId.value = Number(row.id)
  errorMessage.value = ''
  try {
    const actionResult = await applyAction('feedback', Number(row.id), '撤回记录')
    if (!actionResult.ok) throw new Error(actionResult.message)
    // 立即更新弹窗内状态；父列表也会通过 completed 事件重新拉取。
    row.status = '已撤回'
    row.abnormal = true
    emit('completed')
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '撤回失败'
  } finally {
    withdrawingId.value = null
  }
}

async function submit() {
  submitting.value = true
  errorMessage.value = ''
  try {
    result.value = await batchIntake({
      ids: props.rows.map((row) => Number(row.id)),
      batch_no: batchNo,
      operator: operator.value.trim() || undefined,
    })
    emit('completed')
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '批量核收失败'
  } finally {
    submitting.value = false
  }
}

function finish() {
  emit('completed')
  emit('close')
}

function outcomeLabel(outcome: BatchItemResult['outcome']): string {
  return { accepted: '已核收', reused: '复用凭据', rejected: '不予核收', error: '处理异常' }[outcome]
}

function outcomeIcon(outcome: BatchItemResult['outcome']): string {
  return { accepted: '✓', reused: '⟳', rejected: '✕', error: '!' }[outcome]
}
</script>

<template>
  <div class="modal-backdrop" data-testid="ledger-modal" @click.self="emit('close')">
    <div class="modal modal-xwide">
      <h3>训练台账 · 逐条凭据挑出的实际标签</h3>
      <p class="modal-hint">
        训练样本通过逐条纠错核收凭据挑出当轮实际生效标签：同一病例只保留一个标签，
        草稿、无原预测、已撤回与冲突落选凭据不计入；每条合法凭据权重恒为 1，重试不额外加权。
      </p>

      <div class="ledger-toolbar">
        <span v-if="ledger?.batch" class="ledger-batch">
          当前批次：<code>{{ ledger.batch.batch_no }}</code>
          <span class="status-badge" :data-status="ledger.batch.status">{{ ledger.batch.status }}</span>
          <span class="muted">{{ ledger.batch.operator }} · {{ ledger.batch.created_at }}</span>
        </span>
        <button class="btn" type="button" data-testid="ledger-refresh" :disabled="refreshing" @click="refresh">
          {{ refreshing ? '重新裁决中…' : '按最新撤回状态刷新台账' }}
        </button>
      </div>

      <p v-if="loading" class="state-line" role="status">正在汇总训练台账…</p>
      <p v-else-if="errorMessage" class="error-text" role="alert">{{ errorMessage }}</p>
      <template v-else-if="ledger">
        <p v-if="ledger.message && !ledger.entries.length" class="empty-state">{{ ledger.message }}</p>

        <div v-if="ledger.effective_labels.length" class="table-scroll ledger-effective-wrap">
          <table class="data-table compact" data-testid="ledger-effective-table">
            <thead>
              <tr>
                <th>训练样本</th><th>病例/原预测</th><th>设备</th>
                <th>实际生效标签</th><th>采纳凭据</th><th>来源纠错</th><th>权重</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="item in ledger.effective_labels" :key="item.prediction_no"
                  :data-testid="`ledger-effective-${item.prediction_no}`">
                <td>{{ item.sample_no }}</td>
                <td>{{ item.prediction_no }}</td>
                <td>{{ item.device_no }}</td>
                <td><span class="fault-tag new">{{ item.label }}</span></td>
                <td><code>{{ item.receipt_no }}</code></td>
                <td>{{ item.feedback_no }}（{{ item.corrected_at }}）</td>
                <td>{{ item.weight }}</td>
              </tr>
            </tbody>
          </table>
        </div>

        <div v-for="entry in ledger.entries" :key="entry.receipt_no" class="ledger-entry"
             :data-testid="`ledger-entry-${entry.receipt_no}`">
          <header class="ledger-entry-head">
            <code>{{ entry.receipt_no }}</code>
            <span>{{ entry.feedback_no }} · {{ entry.corrected_at }}</span>
            <span class="status-badge" :data-state="entry.decision_state">{{ entry.decision_state }}</span>
            <span class="muted">样本 {{ entry.sample_no }} · 权重 {{ entry.weight }}</span>
          </header>
          <p class="ledger-reason">{{ entry.decision_reason }}</p>
          <TrialCompareCard v-if="entry.adopted && entry.trial_compare" :data="entry.trial_compare" />
        </div>

        <div v-if="ledger.guardrails.length" class="guardrail-box" data-testid="ledger-guardrails">
          <h4>被挡在新一轮试算之外的纠错</h4>
          <ul>
            <li v-for="guard in ledger.guardrails" :key="guard.feedback_id">
              <strong>{{ guard.feedback_no }}</strong>
              <span class="status-badge" :data-status="guard.status">{{ guard.status }}</span>
              标签「{{ guard.label }}」——{{ guard.reason }}
            </li>
          </ul>
        </div>
      </template>

      <div class="page-actions modal-actions">
        <button class="btn primary" type="button" data-testid="ledger-close" @click="emit('close')">关闭</button>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'

import { getTrainingLedger, refreshLedger, type TrainingLedger } from '@/api/workflow'
import TrialCompareCard from './TrialCompareCard.vue'

const emit = defineEmits<{ (event: 'close'): void }>()

const ledger = ref<TrainingLedger | null>(null)
const loading = ref(true)
const refreshing = ref(false)
const errorMessage = ref('')

async function load() {
  loading.value = true
  errorMessage.value = ''
  try {
    ledger.value = await getTrainingLedger()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '训练台账读取失败'
  } finally {
    loading.value = false
  }
}

async function refresh() {
  refreshing.value = true
  try {
    await refreshLedger()
    await load()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '台账刷新失败'
  } finally {
    refreshing.value = false
  }
}

onMounted(load)
</script>

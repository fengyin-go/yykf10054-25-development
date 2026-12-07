<template>
  <div class="modal-backdrop" data-testid="trace-modal" @click.self="emit('close')">
    <div class="modal modal-wide">
      <h3>纠错时间追溯 · 原预测病例链</h3>
      <p class="modal-hint">
        在病例列表多选后，按纠错时间从早到晚逐条追到原预测；每条纠错关联的核收凭据与采纳状态一并展示。
      </p>

      <p v-if="loading" class="state-line" role="status">正在按纠错时间追溯…</p>
      <p v-else-if="errorMessage" class="error-text" role="alert">{{ errorMessage }}</p>
      <p v-else-if="!chains.length" class="empty-state">所选病例未匹配到原预测或纠错记录。</p>

      <div v-for="chain in chains" :key="chain.prediction_id" class="trace-chain"
           :data-testid="`trace-chain-${chain.prediction_id}`">
        <header class="trace-chain-head">
          <div>
            <strong>{{ chain.prediction_no }}</strong>
            <span class="trial-device">{{ chain.device_no || '未登记设备' }}</span>
          </div>
          <span class="status-badge" data-status="已确认">
            原预测：{{ chain.predicted_fault }}（{{ chain.predicted_confidence }}）
          </span>
        </header>

        <ol class="trace-timeline">
          <li v-for="correction in chain.corrections" :key="correction.feedback_id"
              class="trace-node" :data-testid="`trace-node-${correction.feedback_id}`"
              :data-status="correction.status">
            <span class="trace-dot" :class="`dot-${correction.status}`"></span>
            <div class="trace-body">
              <p class="trace-time">
                <code>{{ correction.time_sort }}</code>
                <span class="status-badge" :data-status="correction.status">{{ correction.status }}</span>
              </p>
              <p class="trace-title">
                {{ correction.feedback_no }} 纠正为
                <strong class="fault-tag new">{{ correction.label }}</strong>
                <span class="trace-operator">填报人：{{ correction.operator }}</span>
              </p>
              <p v-if="correction.note" class="trace-note">{{ correction.note }}</p>
              <p class="trace-receipt">
                <template v-if="correction.receipt_no">
                  核收凭据：<code>{{ correction.receipt_no }}</code>
                  <span v-if="correction.receipt_state" class="receipt-state"
                        :data-state="correction.receipt_state">{{ correction.receipt_state }}</span>
                  <span v-if="correction.adoption_state" class="receipt-state adoption"
                        :data-state="correction.adoption_state">{{ correction.adoption_state }}</span>
                </template>
                <span v-else class="muted">尚未生成核收凭据（草稿/撤回/未核收）</span>
              </p>
            </div>
          </li>
          <li v-if="!chain.corrections.length" class="trace-empty">该病例暂无纠错记录。</li>
        </ol>
      </div>

      <div class="page-actions modal-actions">
        <button class="btn primary" type="button" data-testid="trace-close" @click="emit('close')">关闭</button>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'

import { correctionTrace, type TraceChain } from '@/api/workflow'

const props = defineProps<{ ids: Array<number | string> }>()
const emit = defineEmits<{ (event: 'close'): void }>()

const chains = ref<TraceChain[]>([])
const loading = ref(true)
const errorMessage = ref('')

onMounted(async () => {
  try {
    const result = await correctionTrace(props.ids)
    chains.value = result.chains
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '纠错追溯失败'
  } finally {
    loading.value = false
  }
})
</script>

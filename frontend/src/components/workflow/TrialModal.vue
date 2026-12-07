<template>
  <div class="modal-backdrop" data-testid="trial-modal" @click.self="emit('close')">
    <div class="modal modal-wide">
      <h3>模型试算 · 纠错影响对照</h3>
      <p class="modal-hint">
        对所选病例使用与原预测完全相同的输入重新试诊：一轮全频谱规则评分叠加当轮逐条凭据挑出的生效标签，
        并与当前在线输出的故障依据逐项对照。
      </p>

      <p v-if="loading" class="state-line" role="status">正在用真实样本输入试算…</p>
      <p v-else-if="errorMessage" class="error-text" role="alert">{{ errorMessage }}</p>
      <p v-else-if="!items.length" class="empty-state">没有可试算的病例。</p>

      <TrialCompareCard v-for="item in items" :key="item.prediction_id" :data="item" />

      <div class="page-actions modal-actions">
        <button class="btn primary" type="button" data-testid="trial-close" @click="emit('close')">关闭</button>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'

import { trialBatch, type TrialCompare } from '@/api/workflow'
import TrialCompareCard from './TrialCompareCard.vue'

const props = defineProps<{ ids: Array<number | string> }>()
const emit = defineEmits<{ (event: 'close'): void }>()

const items = ref<TrialCompare[]>([])
const loading = ref(true)
const errorMessage = ref('')

onMounted(async () => {
  try {
    const result = await trialBatch(props.ids)
    items.value = result.items
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '模型试算失败'
  } finally {
    loading.value = false
  }
})
</script>

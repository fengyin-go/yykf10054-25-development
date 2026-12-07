<template>
  <article class="trial-card" :data-testid="`trial-card-${data.prediction_id}`">
    <header class="trial-card-head">
      <div>
        <strong>{{ data.prediction_no }}</strong>
        <span class="trial-device">{{ data.device_no }}</span>
      </div>
      <span class="trial-change" :class="{ changed: data.changed }">
        {{ data.changed ? '诊断发生变化' : '诊断保持一致' }}
      </span>
    </header>

    <div class="trial-cols">
      <section class="trial-col current">
        <h4>当前在线输出（{{ data.current.model_version }}）</h4>
        <p class="trial-label">
          <span class="fault-tag old">{{ data.current.label }}</span>
          <span class="trial-conf">置信度 {{ formatConfidence(data.current.confidence) }}</span>
        </p>
        <ul class="basis-list">
          <li v-for="(item, index) in data.current.basis" :key="`c-${index}`">{{ item }}</li>
        </ul>
      </section>

      <section class="trial-col trial">
        <h4>新一轮模型试算（全频谱规则 + 当轮核收标签）</h4>
        <p class="trial-label">
          <span class="fault-tag new">{{ data.trial.label }}</span>
          <span class="trial-conf">置信度 {{ formatConfidence(data.trial.confidence) }}</span>
        </p>
        <ul class="basis-list">
          <li v-for="(item, index) in data.trial.basis" :key="`t-${index}`">{{ item }}</li>
        </ul>
        <div v-if="data.trial.influences.length" class="influence-box">
          <p class="influence-title">影响本次试算的逐条纠错核收凭据：</p>
          <div v-for="inf in data.trial.influences" :key="inf.receipt_no" class="influence-item">
            <code>{{ inf.receipt_no }}</code>
            <span>纠错 {{ inf.feedback_no }} 的生效标签「{{ inf.label }}」</span>
            <span class="influence-weight">相似度 {{ inf.similarity.toFixed(2) }} · 贡献 {{ inf.contribution.toFixed(1) }}</span>
          </div>
        </div>
        <div v-if="data.basis_diff.added_evidence.length" class="basis-diff">
          <p class="influence-title">试算新增故障依据：</p>
          <span v-for="ev in data.basis_diff.added_evidence" :key="ev.rule_id" class="evidence-chip added">
            {{ ev.text }}
          </span>
        </div>
      </section>
    </div>
  </article>
</template>

<script setup lang="ts">
import type { TrialCompare } from '@/api/workflow'

defineProps<{ data: TrialCompare }>()

function formatConfidence(value: number): string {
  return `${(Number(value) * 100).toFixed(1)}%`
}
</script>

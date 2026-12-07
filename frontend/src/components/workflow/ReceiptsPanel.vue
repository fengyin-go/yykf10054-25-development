<template>
  <section class="receipts-panel" data-testid="receipts-panel">
    <header class="panel-head">
      <div>
        <h3>批量核收批次与逐条纠错核收凭据</h3>
        <p class="panel-desc">
          训练人员凭凭据办理采纳；批次失败重试只复用已核收凭据，不会对样本重复加权。
        </p>
      </div>
      <button class="btn" type="button" data-testid="receipts-reload" @click="reload">刷新凭据</button>
    </header>

    <p v-if="loading" class="state-line" role="status">正在读取核收台账…</p>
    <p v-else-if="errorMessage" class="error-text" role="alert">{{ errorMessage }}</p>

    <template v-else>
      <div v-if="batches.length" class="batch-cards">
        <article v-for="batch in batches" :key="batch.id" class="batch-card"
                 :data-testid="`batch-card-${batch.batch_no}`">
          <header>
            <code>{{ batch.batch_no }}</code>
            <span class="status-badge" :data-status="batch.status">{{ batch.status }}</span>
          </header>
          <p class="batch-meta">
            {{ batch.operator }} · 创建 {{ batch.created_at }} ·
            新核收 {{ batch.counts?.accepted ?? 0 }} / 复用 {{ batch.counts?.reused ?? 0 }} /
            驳回 {{ batch.counts?.rejected ?? 0 }} / 异常 {{ batch.counts?.error ?? 0 }}
          </p>
          <ul class="batch-effective">
            <li v-for="item in batch.effective_labels ?? []" :key="item.prediction_no">
              病例 {{ item.prediction_no }} → <strong>{{ item.label }}</strong>
              <code>{{ item.receipt_no }}</code>
            </li>
          </ul>
          <button
            class="btn small"
            type="button"
            :data-testid="`retry-batch-${batch.batch_no}`"
            :disabled="retryingNo === batch.batch_no"
            @click="retry(batch.batch_no)"
          >
            {{ retryingNo === batch.batch_no ? '重试中…' : '失败重试 / 幂等重跑' }}
          </button>
        </article>
      </div>
      <p v-else class="empty-state">尚无核收批次：在上方勾选已确认纠错后点击「批量核收纠错」。</p>

      <div v-if="receipts.length" class="table-scroll receipt-table-wrap">
        <table class="data-table compact">
          <thead>
            <tr>
              <th>核收凭据号</th><th>所属批次</th><th>纠错编号</th><th>原预测病例</th>
              <th>生效标签</th><th>纠错时间</th><th>核收人</th><th>权重</th><th>凭据状态</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="receipt in receipts" :key="receipt.id" :data-testid="`receipt-row-${receipt.receipt_no}`">
              <td><code>{{ receipt.receipt_no }}</code></td>
              <td><code>{{ receipt.batch_no }}</code></td>
              <td>{{ receipt.feedback_no }}</td>
              <td>{{ receipt.prediction_no }}</td>
              <td><span class="fault-tag new">{{ receipt.label }}</span></td>
              <td>{{ receipt.corrected_at }}</td>
              <td>{{ receipt.operator }}</td>
              <td>{{ receipt.weight }}</td>
              <td>
                <span class="status-badge" :data-state="receipt.adoption_state || receipt.state">
                  {{ receipt.adoption_state || receipt.state }}
                </span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </template>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'

import { listBatches, listReceipts, retryBatch, type CorrectionBatch, type Receipt } from '@/api/workflow'

const emit = defineEmits<{ (event: 'changed'): void }>()

const batches = ref<CorrectionBatch[]>([])
const receipts = ref<Receipt[]>([])
const loading = ref(true)
const errorMessage = ref('')
const retryingNo = ref('')

async function reload() {
  loading.value = true
  errorMessage.value = ''
  try {
    const [batchPayload, receiptPayload] = await Promise.all([listBatches(), listReceipts()])
    batches.value = batchPayload.items
    receipts.value = receiptPayload.items
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '核收台账读取失败'
  } finally {
    loading.value = false
  }
}

async function retry(batchNo: string) {
  retryingNo.value = batchNo
  errorMessage.value = ''
  try {
    await retryBatch(batchNo)
    await reload()
    emit('changed')
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '批次重试失败'
  } finally {
    retryingNo.value = ''
  }
}

defineExpose({ reload })
onMounted(reload)
</script>

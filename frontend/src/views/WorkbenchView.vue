<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button
          v-if="meta.key === 'feedback'"
          class="btn primary"
          data-testid="batch-intake-open"
          type="button"
          @click="openBatchIntake"
        >
          批量核收纠错<span v-if="selectedIds.length">（{{ selectedIds.length }}）</span>
        </button>
        <button
          v-if="meta.key === 'prediction'"
          class="btn primary"
          data-testid="trace-open"
          type="button"
          @click="openSelectedTrace"
        >
          纠错时间追溯<span v-if="selectedIds.length">（{{ selectedIds.length }}）</span>
        </button>
        <button
          v-if="meta.key === 'prediction'"
          class="btn"
          data-testid="trial-batch-open"
          type="button"
          @click="openSelectedTrial"
        >
          所选病例模型试算
        </button>
        <button
          v-if="meta.key === 'training'"
          class="btn primary"
          data-testid="ledger-open"
          type="button"
          @click="showLedger = true"
        >
          查看训练台账
        </button>
        <button
          v-if="meta.key === 'feedback'"
          class="btn ghost"
          data-testid="reset-scenario"
          type="button"
          @click="resetDemoScenario"
        >
          重置演示场景
        </button>
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <div class="table-scroll"><table class="data-table">
      <thead>
        <tr>
          <th v-if="selectable" class="select-col">
            <input
              type="checkbox"
              data-testid="select-all"
              :checked="allSelected"
              aria-label="全选当前列表"
              @change="toggleAll(($event.target as HTMLInputElement).checked)"
            />
          </th>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-if="selectable" class="select-col">
            <input
              type="checkbox"
              :data-testid="`select-${meta.key}-${row.id}`"
              :checked="selectedIds.includes(Number(row.id))"
              :aria-label="`选择 ${row[meta.fields[0]] ?? row.id}`"
              @change="toggleRow(Number(row.id), ($event.target as HTMLInputElement).checked)"
            />
          </td>
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td>{{ row.status }}</td>
          <td class="row-actions">
            <button
              v-if="meta.key === 'feedback'"
              class="link workflow-link"
              type="button"
              :data-testid="`trace-feedback-${row.id}`"
              @click="traceFeedbackRow(row)"
            >
              追溯原预测
            </button>
            <button
              v-if="meta.key === 'prediction'"
              class="link workflow-link"
              type="button"
              :data-testid="`trial-row-${row.id}`"
              @click="trialPredictionRow(row)"
            >
              模型试算
            </button>
            <button
              v-for="action in meta.actions"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click="runAction(action, row)"
            >
              {{ action }}
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + (selectable ? 3 : 2)" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table></div>

    <ReceiptsPanel
      v-if="meta.key === 'feedback'"
      ref="receiptsPanelRef"
      @changed="reload"
    />

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" :required="meta.fields.slice(0, 3).includes(field)" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>

    <BatchIntakeModal
      v-if="showBatchIntake"
      :rows="selectedRows"
      @close="showBatchIntake = false"
      @completed="handleWorkflowDataChanged"
    />
    <TraceModal
      v-if="showTrace"
      :ids="traceIds"
      @close="showTrace = false"
    />
    <TrialModal
      v-if="showTrial"
      :ids="trialIds"
      @close="showTrial = false"
    />
    <LedgerModal
      v-if="showLedger"
      @close="showLedger = false"
    />
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  createEntry,
  downloadEntries,
  listEntries,
  moduleMeta,
  runAction as applyAction,
} from '@/api/backend-service'
import { resetScenario } from '@/api/workflow'
import type { EntryRow } from '@/data/types'
import BatchIntakeModal from '@/components/workflow/BatchIntakeModal.vue'
import TraceModal from '@/components/workflow/TraceModal.vue'
import TrialModal from '@/components/workflow/TrialModal.vue'
import LedgerModal from '@/components/workflow/LedgerModal.vue'
import ReceiptsPanel from '@/components/workflow/ReceiptsPanel.vue'

const props = defineProps<{ moduleKey: string }>()
const meta = moduleMeta(props.moduleKey)
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const filters = ref<Record<string, string>>({})
const filterFields = meta.fields.slice(0, 3)
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})

// 批量核收（纠错列表）与多选追溯/试算（病例列表）的多选状态。
const selectable = computed(() => meta.key === 'feedback' || meta.key === 'prediction')
const selectedIds = ref<number[]>([])
const allSelected = computed(
  () => rows.value.length > 0 && rows.value.every((row) => selectedIds.value.includes(Number(row.id))),
)
const selectedRows = computed(() =>
  rows.value.filter((row) => selectedIds.value.includes(Number(row.id))),
)
const showBatchIntake = ref(false)
const showTrace = ref(false)
const showTrial = ref(false)
const showLedger = ref(false)
const traceIds = ref<Array<number | string>>([])
const trialIds = ref<Array<number | string>>([])
const receiptsPanelRef = ref<{ reload: () => Promise<void> } | null>(null)
const stats = computed(() => [
  { label: meta.metrics[0], value: total.value },
  { label: meta.metrics[1], value: rows.value.filter((row) => row.status === meta.statuses[1]).length },
  {
    label: meta.metrics[2],
    value: rows.value.filter((row) => row.status === (meta.statuses.includes('已确认') ? '已确认' : meta.statuses[meta.statuses.length - 1])).length,
  },
])
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)

function resetFilters() {
  filters.value = {}
  void reload()
}

async function exportRows() {
  errorMessage.value = ''
  try {
    await downloadEntries(meta.key, filters.value)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '导出失败'
  }
}

function openCreate() {
  createValues.value = Object.fromEntries(meta.fields.map((field) => [field, '']))
  errorMessage.value = ''
  showCreate.value = true
}

async function submitCreate() {
  creating.value = true
  errorMessage.value = ''
  try {
    const result = await createEntry(meta.key, createValues.value)
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

async function runAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  try {
    const result = await applyAction(meta.key, Number(row.id), action)
    if (!result.ok) throw new Error(result.message)
    await reload()
    if (meta.key === 'feedback') await receiptsPanelRef.value?.reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

function toggleRow(id: number, checked: boolean) {
  if (checked) {
    if (!selectedIds.value.includes(id)) selectedIds.value.push(id)
  } else {
    selectedIds.value = selectedIds.value.filter((item) => item !== id)
  }
}

function toggleAll(checked: boolean) {
  const visibleIds = rows.value.map((row) => Number(row.id))
  if (checked) {
    selectedIds.value = Array.from(new Set([...selectedIds.value, ...visibleIds]))
  } else {
    selectedIds.value = selectedIds.value.filter((id) => !visibleIds.includes(id))
  }
}

function openBatchIntake() {
  errorMessage.value = ''
  if (!selectedRows.value.length) {
    errorMessage.value = '请先在纠错列表勾选至少一条纠错，再进行批量核收'
    return
  }
  showBatchIntake.value = true
}

function openSelectedTrace() {
  errorMessage.value = ''
  if (!selectedIds.value.length) {
    errorMessage.value = '请先在病例列表勾选要追溯的预测病例'
    return
  }
  traceIds.value = [...selectedIds.value]
  showTrace.value = true
}

function openSelectedTrial() {
  errorMessage.value = ''
  if (!selectedIds.value.length) {
    errorMessage.value = '请先在病例列表勾选要试算的预测病例'
    return
  }
  trialIds.value = [...selectedIds.value]
  showTrial.value = true
}

function traceFeedbackRow(row: EntryRow) {
  const linked = (row['原预测id'] ?? row['原预测编号'] ?? row['错误预测']) as number | string
  traceIds.value = [linked]
  showTrace.value = true
}

function trialPredictionRow(row: EntryRow) {
  trialIds.value = [Number(row.id)]
  showTrial.value = true
}

function handleWorkflowDataChanged() {
  void reload()
  void receiptsPanelRef.value?.reload()
}

async function resetDemoScenario() {
  if (!window.confirm('将清空批量核收批次与凭据，并把纠错场景恢复到初始状态，确定继续？')) return
  errorMessage.value = ''
  try {
    await resetScenario()
    selectedIds.value = []
    await reload()
    await receiptsPanelRef.value?.reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '场景重置失败'
  }
}

let requestNumber = 0
async function reload() {
  const current = ++requestNumber
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    if (current !== requestNumber) return
    rows.value = payload.items
    total.value = payload.total
  } catch (error) {
    if (current === requestNumber) errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

onMounted(reload)
</script>

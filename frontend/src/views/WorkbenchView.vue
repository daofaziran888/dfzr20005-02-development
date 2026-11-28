<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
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

    <table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td>{{ row.status }}</td>
          <td class="row-actions">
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
            <button
              v-if="meta.key === 'blending_honey'"
              class="link"
              type="button"
              :data-testid="`eligibility-${row.id}`"
              @click="checkEligibility(row)"
            >
              查领用资格
            </button>
            <button
              v-if="meta.key === 'concentrate'"
              class="link"
              type="button"
              :data-testid="`allocation-${row.id}`"
              @click="showAllocation(row)"
            >
              查可调配量
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 2" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table>

    <div v-if="detail" class="detail-panel" :data-testid="`detail-${detail.title}`">
      <header class="detail-head">
        <h3>{{ detail.title }}</h3>
        <button class="btn ghost" data-testid="detail-close" type="button" @click="detail = null">关闭</button>
      </header>
      <p v-if="detail.message" class="detail-message">{{ detail.message }}</p>
      <dl class="detail-grid">
        <template v-for="item in detail.items" :key="item.label">
          <dt>{{ item.label }}</dt>
          <dd>{{ item.value }}</dd>
        </template>
      </dl>
    </div>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in createFields" :key="field" class="create-field">
          <span>{{ field }}<template v-if="isOptional(field)">（选填）</template></span>
          <input
            v-model="createValues[field]"
            :data-testid="`create-${field}`"
            :required="!isOptional(field)"
          />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <div v-if="pendingAction" class="modal-backdrop" data-testid="action-modal">
      <form class="modal" @submit.prevent="submitAction">
        <h3>{{ pendingAction.action }} · {{ pendingAction.row.id ?? '' }}</h3>
        <label v-for="field in pendingAction.fields" :key="field" class="create-field">
          <span>{{ field }}<template v-if="isActionOptional(field)">（选填）</template></span>
          <input
            v-model="pendingAction.values[field]"
            :data-testid="`action-value-${field}`"
            :required="!isActionOptional(field)"
          />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="pendingAction = null">取消</button>
          <button class="btn primary" data-testid="submit-action" type="submit" :disabled="acting">
            {{ acting ? '办理中…' : '确认办理' }}
          </button>
        </div>
      </form>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  createEntry,
  downloadEntries,
  listEntries,
  loadAllocation,
  loadEligibility,
  loadFormula,
  moduleMeta,
  runAction as applyAction,
} from '@/api/backend-service'
import type { EntryRow } from '@/data/types'

type DetailItem = { label: string; value: string | number | null }
type Detail = { title: string; message: string; items: DetailItem[] }
type PendingAction = {
  action: string
  row: EntryRow
  fields: string[]
  values: Record<string, string>
}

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
const detail = ref<Detail | null>(null)
const pendingAction = ref<PendingAction | null>(null)
const acting = ref(false)
const createFields = computed(() => meta.createFields ?? meta.fields)
const stats = computed(() => [
  { label: meta.metrics[0], value: total.value },
  { label: meta.metrics[1], value: rows.value.filter((row) => row.status === meta.statuses[1]).length },
  {
    label: meta.metrics[2],
    value: rows.value.filter((row) => row.status === meta.statuses[meta.statuses.length - 1]).length,
  },
])
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)

function isOptional(field: string) {
  return (meta.optionalFields ?? []).includes(field)
}

function isActionOptional(field: string) {
  if (field === '皮重凭据状态') return true
  if (field === '量差处理') return true
  return false
}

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
  createValues.value = Object.fromEntries(createFields.value.map((field) => [field, '']))
  errorMessage.value = ''
  showCreate.value = true
}

async function submitCreate() {
  creating.value = true
  errorMessage.value = ''
  try {
    const values = Object.fromEntries(
      Object.entries(createValues.value).filter(([, value]) => value.trim() !== ''),
    )
    const result = await createEntry(meta.key, values)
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
  const fields = meta.actionFields?.[action] ?? []
  if (fields.length) {
    pendingAction.value = {
      action,
      row,
      fields,
      values: Object.fromEntries(
        fields.map((field) => [field, prefilledActionValue(field, row)] as const),
      ),
    }
    return
  }
  await executeAction(action, row, {})
}

function prefilledActionValue(field: string, row: EntryRow): string {
  if (field !== '本次领料量') return ''
  const pending = String(row['待领重量'] ?? '')
  return pending === '—' ? '' : pending
}

async function submitAction() {
  const current = pendingAction.value
  if (!current) return
  acting.value = true
  errorMessage.value = ''
  try {
    const values = Object.fromEntries(
      Object.entries(current.values).filter(([, value]) => value.trim() !== ''),
    )
    const ok = await executeAction(current.action, current.row, values)
    if (ok) pendingAction.value = null
  } finally {
    acting.value = false
  }
}

async function executeAction(
  action: string,
  row: EntryRow,
  values: Record<string, string>,
): Promise<boolean> {
  errorMessage.value = ''
  try {
    const result = await applyAction(meta.key, Number(row.id), action, values)
    if (!result.ok) throw new Error(result.message)
    await reload()
    return true
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
    return false
  }
}

async function checkEligibility(row: EntryRow) {
  errorMessage.value = ''
  try {
    const info = await loadEligibility(Number(row.id))
    const formula = await loadFormula(Number(row.id))
    detail.value = {
      title: `领用资格 · 配方 ${row.id}`,
      message: info.message,
      items: [
        { label: '结论', value: info.ok ? '可受理' : '无法受理' },
        { label: '配方员', value: info['配方员'] ?? '—' },
        { label: '申请领料量', value: fmtKg(info['申请领料量_kg']) },
        { label: '已扣量', value: fmtKg(info['已扣量_kg']) },
        { label: '待领量', value: fmtKg(info['待领量_kg']) },
        { label: '可调配上限', value: fmtKg(info['可调配上限_kg']) },
        { label: '可调配余量', value: fmtKg(info['可调配余量_kg']) },
        { label: '缺口', value: fmtKg(info['缺口_kg']) },
        { label: '登记时可调配上限', value: fmtKg(info['登记时可调配上限_kg']) },
        { label: '登记时余量', value: fmtKg(info['登记时余量_kg']) },
        { label: '当前状态', value: String(formula.status ?? row.status) },
      ],
    }
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '领用资格读取失败'
  }
}

async function showAllocation(row: EntryRow) {
  errorMessage.value = ''
  try {
    const info = await loadAllocation(Number(row.id))
    const ledger = info['领用凭据'].length
      ? info['领用凭据']
          .map((item) => `${fmtKg(item['重量_kg'])}（领用时可调配上限 ${fmtKg(item['可调配上限_kg'])}）`)
          .join('；')
      : '—'
    detail.value = {
      title: `可调配量 · 浓缩记录 ${row.id}`,
      message: info.message,
      items: [
        { label: '可调配上限', value: fmtKg(info['可调配上限_kg']) },
        { label: '已领用', value: fmtKg(info['已领用_kg']) },
        { label: '可调配余量', value: fmtKg(info['可调配余量_kg']) },
        { label: '进料差额', value: info['量差'] ?? '—' },
        { label: '适用量差', value: info['适用量差'] ?? '—' },
        { label: '补核新增可领空间', value: fmtKg(info['补核新增可领空间_kg']) },
        { label: '皮重凭据', value: info['皮重凭据'] ?? '待核' },
        { label: '量差处理', value: info['量差处理'] ?? '—' },
        { label: '领用凭据', value: ledger },
      ],
    }
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '可调配重量读取失败'
  }
}

function fmtKg(value: number | null | undefined) {
  if (value === null || value === undefined) return '—'
  return `${value}kg`
}

async function reload() {
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    rows.value = payload.items
    total.value = payload.total
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

onMounted(reload)
</script>

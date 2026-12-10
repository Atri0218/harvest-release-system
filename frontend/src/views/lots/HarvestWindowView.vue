<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { ArrowRight, MagicStick, Refresh, Sunny } from '@element-plus/icons-vue'
import { lotApi } from '@/api'
import { agentPlatformApi } from '@/api/agentPlatform'
import PageHeader from '@/components/PageHeader.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { useAuthStore } from '@/stores/auth'
import type { HarvestWindow, HarvestWindowItem } from '@/types'
import { formatDate } from '@/utils/format'

const router = useRouter()
const auth = useAuthStore()
const loading = ref(false)
const agentRunning = ref(false)
const creatingCycleId = ref<number | null>(null)
const data = ref<HarvestWindow | null>(null)
const horizon = ref(30)
const statusFilter = ref('')

const items = computed(() => data.value?.items || [])
const summary = computed(
  () => data.value?.summary || { ready: 0, waiting: 0, conflict: 0, unknown: 0 },
)

const cards = computed(() => [
  { key: 'ready', label: '已进入窗口', value: summary.value.ready, tone: 'ok', hint: '成熟且已过安全间隔期' },
  { key: 'waiting', label: '还未到窗口', value: summary.value.waiting, tone: 'wait', hint: '成熟或间隔期未到' },
  { key: 'conflict', label: '计划冲突', value: summary.value.conflict, tone: 'bad', hint: '计划日早于综合可采日' },
  { key: 'unknown', label: '证据不足', value: summary.value.unknown, tone: 'muted', hint: '缺定植日、成熟周期或登记证' },
])

const visibleItems = computed(() =>
  statusFilter.value ? items.value.filter((row) => row.status === statusFilter.value) : items.value,
)
const canCreateLot = computed(() => auth.user?.role === 'operator')
const canRunForecastAgent = computed(() =>
  ['admin', 'operator', 'qc'].includes(auth.user?.role || ''),
)

async function load() {
  loading.value = true
  try {
    const { data: payload } = await lotApi.harvestWindow({ horizon_days: horizon.value })
    data.value = payload
  } finally {
    loading.value = false
  }
}

function remainingText(row: HarvestWindowItem) {
  if (row.status === 'unknown') return '无法判定'
  if (row.remaining_days == null) return '无间隔期限制'
  if (row.remaining_days <= 0) return `已可采 ${Math.abs(row.remaining_days)} 天`
  return `还需 ${row.remaining_days} 天`
}

function toggleStatus(key: string) {
  statusFilter.value = statusFilter.value === key ? '' : key
}

async function openLot(row: HarvestWindowItem) {
  if (row.active_lot_id) {
    router.push(`/lots/${row.active_lot_id}`)
    return
  }
  if (!canCreateLot.value) {
    ElMessage.warning('只有生产统计员可以上报并创建采收批次')
    return
  }
  if (row.status === 'unknown') {
    ElMessage.warning('预测证据不足，不能创建批次')
    return
  }
  const plannedDate = row.planned_harvest_date || row.earliest_harvest_date
  if (!plannedDate) {
    ElMessage.warning('当前没有可用的计划采收日')
    return
  }
  await ElMessageBox.confirm(
    `地块：${row.plot_code}\n作物：${row.crop_name}\n计划采收日：${plannedDate}\n\n确认创建 planned 批次草稿？`,
    '创建采收批次',
    {
      type: 'warning',
      confirmButtonText: '确认创建',
      cancelButtonText: '取消',
    },
  )
  creatingCycleId.value = row.cycle_id
  try {
    const { data } = await lotApi.createFromForecast({
      cycle_id: row.cycle_id,
      planned_harvest_date: plannedDate,
    })
    ElMessage.success(data.summary)
    router.push(`/lots/${data.data.lot_id}`)
  } finally {
    creatingCycleId.value = null
  }
}

async function runForecastAgent() {
  agentRunning.value = true
  try {
    const horizonText = horizon.value ? `未来${horizon.value}天` : '当前'
    const { data } = await agentPlatformApi.run(
      'harvest',
      `${horizonText}有哪些农作物快采收了，请生成采收预测候选`,
    )
    await load()
    ElMessage.success(
      data.answer ? '采收预测 Agent 已完成，候选清单已同步' : '预测已执行',
    )
  } finally {
    agentRunning.value = false
  }
}

onMounted(load)
</script>

<template>
  <div class="page-shell">
    <PageHeader
      eyebrow="采收排产"
      title="采收预测清单"
      description="结合定植日、成熟周期和农药安全间隔期，列出即将进入采收窗口的地块；预测仍需生产统计员确认后才能创建批次。"
    >
      <el-select v-model="horizon" style="width: 132px" @change="load">
        <el-option label="未来 7 天" :value="7" />
        <el-option label="未来 15 天" :value="15" />
        <el-option label="未来 30 天" :value="30" />
        <el-option label="不限天数" :value="0" />
      </el-select>
      <el-button
        v-if="canRunForecastAgent"
        :icon="MagicStick"
        :loading="agentRunning"
        @click="runForecastAgent"
      >
        运行预测 Agent
      </el-button>
      <el-button :icon="Refresh" :loading="loading" @click="load">刷新</el-button>
    </PageHeader>

    <section class="rule-guide">
      <div>
        <span>01</span>
        <b>预测成熟窗口</b>
        <small>定植日加品种成熟周期上下限</small>
      </div>
      <i><ArrowRight /></i>
      <div>
        <span>02</span>
        <b>叠加安全间隔期</b>
        <small>成熟日与间隔期结束日取更晚者</small>
      </div>
      <i><ArrowRight /></i>
      <div>
        <span>03</span>
        <b>识别计划冲突</b>
        <small>计划早于综合可采日即标为冲突</small>
      </div>
      <i><ArrowRight /></i>
      <div>
        <span>04</span>
        <b>证据不全不猜</b>
        <small>缺成熟数据或间隔期不给预测日</small>
      </div>
    </section>

    <section class="metric-row">
      <button
        v-for="card in cards"
        :key="card.key"
        type="button"
        class="metric-card"
        :class="[`metric-card--${card.tone}`, { 'is-active': statusFilter === card.key }]"
        @click="toggleStatus(card.key)"
      >
        <span class="metric-card__label">{{ card.label }}</span>
        <strong>{{ card.value }}</strong>
        <small>{{ card.hint }}</small>
      </button>
    </section>

    <section class="surface window-table">
      <div class="surface-head">
        <div>
          <h2 class="surface-title">
            地块清单
            <span v-if="statusFilter" class="filter-note">已筛选：{{ statusFilter }}</span>
          </h2>
          <p class="surface-subtitle">
            生成的排产清单共 {{ items.length }} 条，点击上方卡片可筛选；点地块可进入对应批次
          </p>
        </div>
        <div class="toolbar">
          <el-button v-if="statusFilter" link @click="statusFilter = ''">清除筛选</el-button>
        </div>
      </div>

      <el-table v-loading="loading" :data="visibleItems" size="large" empty-text="暂无符合条件的地块">
        <el-table-column label="地块" min-width="170">
          <template #default="{ row }">
            <div class="plot-cell">
              <b>{{ row.plot_code }} · {{ row.plot_name }}</b>
              <span>{{ row.base_name || '未关联基地' }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="作物 / 茬口" min-width="150">
          <template #default="{ row }">
            <div class="plot-cell">
              <b>{{ row.crop_name }}<em v-if="row.variety"> · {{ row.variety }}</em></b>
              <span>{{ row.season }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="计划采收" width="112">
          <template #default="{ row }">
            <span :class="{ muted: !row.planned_harvest_date }">
              {{ formatDate(row.planned_harvest_date) }}
            </span>
          </template>
        </el-table-column>
        <el-table-column label="预测成熟窗口" min-width="180">
          <template #default="{ row }">
            <div class="plot-cell">
              <b v-if="row.maturity_start_date">
                {{ formatDate(row.maturity_start_date) }} – {{ formatDate(row.maturity_end_date) }}
              </b>
              <span v-else class="text-danger">缺定植日或成熟周期</span>
              <span v-if="row.maturity_days_min != null">
                周期 {{ row.maturity_days_min }}–{{ row.maturity_days_max }} 天
              </span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="最近施药 / 间隔期" width="150">
          <template #default="{ row }">
            <div class="plot-cell">
              <b class="tabular">{{ formatDate(row.latest_spray_date) }}</b>
              <span v-if="row.phi_days != null">间隔期 {{ row.phi_days }} 天</span>
              <span v-else>无施药记录</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="综合最早可采日" width="160">
          <template #default="{ row }">
            <div class="plot-cell">
              <b class="tabular">{{ formatDate(row.earliest_harvest_date) }}</b>
              <span :class="{ 'text-danger': row.status === 'conflict' }">{{ remainingText(row) }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="判定" width="118">
          <template #default="{ row }"><StatusBadge :status="row.status" /></template>
        </el-table-column>
        <el-table-column label="判定说明" min-width="240">
          <template #default="{ row }">
            <div class="note-cell">
              <span>{{ row.note }}</span>
              <small v-if="row.blocking_item">卡口：{{ row.blocking_item }}</small>
              <small v-if="row.prediction_basis">依据：{{ row.prediction_basis }}</small>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="批次" width="118" fixed="right">
          <template #default="{ row }">
            <el-button
              link
              type="primary"
              :icon="row.active_lot_id ? ArrowRight : Sunny"
              :loading="creatingCycleId === row.cycle_id"
              :disabled="!row.active_lot_id && (!canCreateLot || row.status === 'unknown')"
              @click="openLot(row)"
            >
              {{
                row.active_lot_id
                  ? row.active_lot_no
                  : canCreateLot
                    ? '去建批次'
                    : '仅生产统计员'
              }}
            </el-button>
          </template>
        </el-table-column>
      </el-table>
      <div v-if="!visibleItems.length && !loading" class="empty-hint">
        当前范围内没有待采收的地块。可以放宽天数范围，或先在「基地与地块」里建立种植茬口。
      </div>
    </section>
  </div>
</template>

<style scoped>
.rule-guide {
  display: grid;
  align-items: center;
  grid-template-columns: minmax(0, 1fr) 24px minmax(0, 1fr) 24px minmax(0, 1fr) 24px minmax(0, 1fr);
  gap: 10px;
  padding: 16px 18px;
  border: 1px solid #dfe8e2;
  border-radius: 14px;
  background: #f8faf8;
}

.rule-guide div {
  display: grid;
  grid-template-columns: 30px minmax(0, 1fr);
  gap: 2px 10px;
}

.rule-guide span {
  grid-row: span 2;
  display: grid;
  width: 30px;
  height: 30px;
  place-items: center;
  border-radius: 9px;
  color: var(--brand);
  background: var(--brand-soft);
  font-size: 10px;
  font-weight: 750;
}

.rule-guide b {
  color: #33473c;
  font-size: 12px;
}

.rule-guide small {
  color: #8a958f;
  font-size: 11px;
}

.rule-guide > i {
  display: grid;
  place-items: center;
  color: #aeb8b2;
}

.rule-guide svg {
  width: 14px;
}

.metric-row {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
}

.metric-card {
  display: grid;
  align-content: start;
  gap: 2px;
  padding: 16px 18px;
  border: 1px solid var(--line);
  border-radius: 14px;
  background: var(--surface);
  text-align: left;
  cursor: pointer;
  transition:
    border-color 0.16s ease,
    box-shadow 0.16s ease,
    transform 0.16s ease;
}

.metric-card:hover {
  transform: translateY(-1px);
  border-color: #cfded6;
  box-shadow: var(--shadow);
}

.metric-card.is-active {
  border-color: var(--brand);
  box-shadow: 0 0 0 2px var(--brand-soft);
}

.metric-card__label {
  color: #748079;
  font-size: 12px;
  font-weight: 620;
}

.metric-card strong {
  color: #1c3128;
  font-size: 27px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  line-height: 1.25;
}

.metric-card small {
  color: #96a09a;
  font-size: 11px;
}

.metric-card--ok strong {
  color: #27705a;
}

.metric-card--wait strong {
  color: var(--warning);
}

.metric-card--bad strong {
  color: var(--danger);
}

.window-table {
  overflow: hidden;
}

.plot-cell,
.note-cell {
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.plot-cell b {
  color: #263a30;
  font-size: 13px;
  font-weight: 640;
}

.plot-cell em {
  color: #748079;
  font-style: normal;
  font-weight: 500;
}

.plot-cell span,
.note-cell small {
  color: #8a958f;
  font-size: 11px;
  line-height: 1.5;
}

.note-cell span {
  color: #4a5b52;
  font-size: 12px;
  line-height: 1.55;
}

.text-danger {
  color: var(--danger) !important;
}

.filter-note {
  margin-left: 8px;
  color: var(--brand);
  font-size: 12px;
  font-weight: 600;
}

@media (max-width: 1080px) {
  .metric-row {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .rule-guide {
    grid-template-columns: 1fr 1fr;
  }

  .rule-guide > i {
    display: none;
  }
}

@media (max-width: 620px) {
  .metric-row,
  .rule-guide {
    grid-template-columns: 1fr;
  }
}
</style>

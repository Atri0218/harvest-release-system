<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { BarChart } from 'echarts/charts'
import { GridComponent, TooltipComponent } from 'echarts/components'
import { init, use, type ECharts } from 'echarts/core'
import { CanvasRenderer } from 'echarts/renderers'
import {
  Box,
  ChatDotRound,
  CircleCheck,
  Document,
  Plus,
  Upload,
  Warning,
} from '@element-plus/icons-vue'
import { dashboardApi } from '@/api'
import MetricCard from '@/components/MetricCard.vue'
import PageHeader from '@/components/PageHeader.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { useAuthStore } from '@/stores/auth'
import type { DashboardSummary } from '@/types'
import { formatDate } from '@/utils/format'

use([BarChart, GridComponent, TooltipComponent, CanvasRenderer])

const router = useRouter()
const auth = useAuthStore()
const loading = ref(true)
const summary = ref<DashboardSummary | null>(null)
const health = ref<Record<string, any> | null>(null)
const chartEl = ref<HTMLDivElement>()
let chart: ECharts | null = null

const greeting = computed(() => {
  const hour = new Date().getHours()
  if (hour < 11) return '早上好'
  if (hour < 14) return '中午好'
  if (hour < 18) return '下午好'
  return '晚上好'
})

const readinessRate = computed(() => {
  if (!summary.value?.documents_total) return 0
  return Math.round((summary.value.documents_ready / summary.value.documents_total) * 100)
})

function openLot(id: number) {
  router.push(`/lots/${id}`)
}

async function load() {
  loading.value = true
  try {
    const [summaryResult, healthResult] = await Promise.all([
      dashboardApi.summary(),
      dashboardApi.health().catch(() => null),
    ])
    summary.value = summaryResult.data
    health.value = healthResult?.data || null
    await nextTick()
    renderChart()
  } finally {
    loading.value = false
  }
}

function renderChart() {
  if (!chartEl.value) return
  chart ||= init(chartEl.value)
  chart.setOption({
    animationDuration: 700,
    grid: { top: 11, right: 8, bottom: 18, left: 34 },
    xAxis: {
      type: 'category',
      data: ['已就绪', '处理中', '待处理'],
      axisLine: { lineStyle: { color: '#e5ebe7' } },
      axisTick: { show: false },
      axisLabel: { color: '#89948e', fontSize: 10 },
    },
    yAxis: {
      type: 'value',
      minInterval: 1,
      splitLine: { lineStyle: { color: '#eef2ef' } },
      axisLabel: { color: '#a0a9a4', fontSize: 10 },
    },
    series: [
      {
        type: 'bar',
        barWidth: 24,
        data: [
          { value: summary.value?.documents_ready || 0, itemStyle: { color: '#4c8871' } },
          { value: 0, itemStyle: { color: '#d8a56d' } },
          {
            value: Math.max(
              (summary.value?.documents_total || 0) - (summary.value?.documents_ready || 0),
              0,
            ),
            itemStyle: { color: '#dfe6e1' },
          },
        ],
        itemStyle: { borderRadius: [6, 6, 0, 0] },
      },
    ],
    tooltip: { trigger: 'axis', borderColor: '#e2e9e4', textStyle: { color: '#34443c' } },
  })
}

function resize() {
  chart?.resize()
}

onMounted(() => {
  load()
  window.addEventListener('resize', resize)
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', resize)
  chart?.dispose()
})
</script>

<template>
  <div v-loading="loading" class="page-shell">
    <PageHeader
      eyebrow="操作总览"
      :title="`${greeting}，${auth.user?.display_name || '同事'}`"
      description="从待放行批次开始，核对今天的业务进度与知识库运行状态。"
    >
      <el-button :icon="Upload" @click="router.push('/knowledge/documents')">导入资料</el-button>
      <el-button type="primary" :icon="Plus" @click="router.push('/lots')">新建批次</el-button>
    </PageHeader>

    <section class="metric-grid">
      <MetricCard
        label="采收批次"
        :value="summary?.lots_total || 0"
        note="当前可访问的批次总数"
        :icon="Box"
      />
      <MetricCard
        label="待人工放行"
        :value="summary?.pending_release || 0"
        note="需要 QC 核验与签字"
        :icon="CircleCheck"
        tone="amber"
      />
      <MetricCard
        label="核查阻断"
        :value="summary?.blocked_runs || 0"
        note="存在硬性合规问题"
        :icon="Warning"
        tone="red"
      />
      <MetricCard
        label="知识片段"
        :value="summary?.chunks_total || 0"
        note="当前版本可检索文本"
        :icon="Document"
        tone="blue"
      />
    </section>

    <section class="dashboard-grid">
      <div class="surface recent-panel">
        <div class="surface-head">
          <div>
            <h2 class="surface-title">近期采收批次</h2>
            <p class="surface-subtitle">优先处理待放行和已阻断批次</p>
          </div>
          <el-button text type="primary" @click="router.push('/lots')">查看全部</el-button>
        </div>
        <el-table
          :data="summary?.recent_lots || []"
          size="large"
          row-class-name="clickable-lot"
          @row-click="(row: { id: number }) => openLot(row.id)"
        >
          <el-table-column label="批次" min-width="170">
            <template #default="{ row }">
              <div class="lot-cell">
                <b>{{ row.lot_no }}</b>
                <span>{{ row.plot_code || '未关联地块' }} · {{ row.crop_name || '未设置作物' }}</span>
              </div>
            </template>
          </el-table-column>
          <el-table-column label="计划采收" width="116">
            <template #default="{ row }">{{ formatDate(row.planned_harvest_date) }}</template>
          </el-table-column>
          <el-table-column label="核查" width="112">
            <template #default="{ row }">
              <StatusBadge v-if="row.latest_check" :status="row.latest_check.gate_status" />
              <span v-else class="muted">尚未核查</span>
            </template>
          </el-table-column>
          <el-table-column label="状态" width="108">
            <template #default="{ row }"><StatusBadge :status="row.status" /></template>
          </el-table-column>
          <el-table-column label="操作" width="96">
            <template #default="{ row }">
              <el-button link type="primary" @click.stop="openLot(row.id)">打开</el-button>
            </template>
          </el-table-column>
        </el-table>
        <div v-if="!summary?.recent_lots?.length" class="empty-hint">
          尚无批次。新建批次后，核查与放行任务会显示在这里。
        </div>
      </div>

      <aside class="side-column">
        <div class="surface health-card">
          <div class="surface-head">
            <div>
              <h2 class="surface-title">知识库就绪度</h2>
              <p class="surface-subtitle">{{ readinessRate }}% 资料可用于问答</p>
            </div>
            <span class="health-score">{{ readinessRate }}%</span>
          </div>
          <div ref="chartEl" class="readiness-chart" />
          <div class="health-foot">
            <span><i class="ok" /> MySQL 权威数据</span>
            <span><i :class="{ ok: health?.components?.ollama?.ok }" /> Ollama 向量服务</span>
            <span><i :class="{ ok: health?.components?.chat_model?.configured }" /> Qwen 问答模型</span>
          </div>
        </div>

        <div class="surface quick-card">
          <div class="surface-head">
            <div>
              <h2 class="surface-title">快捷操作</h2>
              <p class="surface-subtitle">常用任务入口</p>
            </div>
          </div>
          <div class="quick-list">
            <button type="button" @click="router.push('/lots')">
              <span><Box /></span>
              <div><b>处理采收批次</b><small>核查、处置与人工放行</small></div>
            </button>
            <button type="button" @click="router.push('/chat')">
              <span><ChatDotRound /></span>
              <div><b>向知识库提问</b><small>获取带来源的制度说明</small></div>
            </button>
            <button type="button" @click="router.push('/knowledge/evaluations')">
              <span><Document /></span>
              <div><b>运行问答评估</b><small>验证检索与引用质量</small></div>
            </button>
          </div>
        </div>
      </aside>
    </section>
  </div>
</template>

<style scoped>
.metric-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 14px;
}

.dashboard-grid {
  display: grid;
  align-items: start;
  grid-template-columns: minmax(0, 1.65fr) minmax(300px, 0.8fr);
  gap: 18px;
}

.recent-panel {
  overflow: hidden;
}

.recent-panel :deep(.clickable-lot) {
  cursor: pointer;
}

.lot-cell {
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.lot-cell b {
  color: #263a30;
  font-size: 13px;
}

.lot-cell span {
  color: #8a958f;
  font-size: 11px;
}

.side-column {
  display: grid;
  gap: 18px;
}

.health-card {
  overflow: hidden;
}

.health-score {
  color: var(--brand);
  font-size: 22px;
  font-weight: 700;
  letter-spacing: -0.04em;
}

.readiness-chart {
  height: 150px;
  padding: 8px 14px 0;
}

.health-foot {
  display: grid;
  gap: 9px;
  padding: 12px 22px 20px;
  border-top: 1px solid #f0f3f1;
}

.health-foot span {
  display: flex;
  align-items: center;
  gap: 8px;
  color: #6e7a74;
  font-size: 11px;
}

.health-foot i {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: #c4ccc7;
}

.health-foot i.ok {
  background: #56a073;
  box-shadow: 0 0 0 3px #edf7f1;
}

.quick-list {
  display: grid;
  padding: 10px;
}

.quick-list button {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px;
  border: 0;
  border-radius: 11px;
  text-align: left;
  background: transparent;
  cursor: pointer;
}

.quick-list button:hover {
  background: #f6f9f7;
}

.quick-list button > span {
  display: grid;
  width: 34px;
  height: 34px;
  flex: 0 0 auto;
  place-items: center;
  border-radius: 9px;
  color: var(--brand);
  background: var(--brand-soft);
}

.quick-list :deep(svg) {
  width: 16px;
}

.quick-list button div {
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.quick-list b {
  color: #34443c;
  font-size: 12px;
}

.quick-list small {
  color: #929c96;
  font-size: 10px;
}

@media (max-width: 1100px) {
  .metric-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .dashboard-grid {
    grid-template-columns: 1fr;
  }

  .side-column {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 650px) {
  .side-column {
    grid-template-columns: 1fr;
  }
}
</style>

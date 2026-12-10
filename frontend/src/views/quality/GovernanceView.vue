<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import {
  Bell,
  CircleCheck,
  Download,
  Refresh,
  TrendCharts,
  Warning,
} from '@element-plus/icons-vue'
import { operationApi } from '@/api'
import MetricCard from '@/components/MetricCard.vue'
import PageHeader from '@/components/PageHeader.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { useAuthStore } from '@/stores/auth'
import type { AlertRecord, WeeklyReport } from '@/types'
import { formatDate } from '@/utils/format'

const auth = useAuthStore()
const activeTab = ref('alerts')
const loading = ref(false)
const alerts = ref<AlertRecord[]>([])
const alertTotal = ref(0)
const report = ref<WeeklyReport | null>(null)
const period = ref<[string, string] | null>(null)
const exporting = ref('')
const isAdmin = computed(() => auth.user?.role === 'admin')

async function loadAlerts() {
  loading.value = true
  try {
    const { data } = await operationApi.alerts({ page: 1, page_size: 100, status: 'open' })
    alerts.value = data.items
    alertTotal.value = data.total
  } finally { loading.value = false }
}

async function loadReport() {
  const { data } = await operationApi.weeklyReport({
    period_start: period.value?.[0],
    period_end: period.value?.[1],
  })
  report.value = data
}

async function loadAll() {
  loading.value = true
  try { await Promise.all([loadAlerts(), loadReport()]) } finally { loading.value = false }
}

async function resolve(alert: AlertRecord) {
  await operationApi.resolveAlert(alert.id)
  ElMessage.success('预警已标记为已处理')
  await loadAlerts()
}

async function download(kind: string, filename: string) {
  exporting.value = kind
  try {
    const { data } = await operationApi.exportCsv(kind)
    const url = URL.createObjectURL(data)
    const link = document.createElement('a')
    link.href = url
    link.download = filename
    link.click()
    URL.revokeObjectURL(url)
  } finally { exporting.value = '' }
}

onMounted(loadAll)
</script>

<template>
  <div class="page-shell">
    <PageHeader
      eyebrow="ALERT & REPORT"
      title="预警与周报"
      description="集中处理登记证失效、核查阻断、处置逾期和知识库失败等异常，并导出业务台账。"
    >
      <el-button :icon="Refresh" :loading="loading" @click="loadAll">刷新</el-button>
    </PageHeader>

    <el-tabs v-model="activeTab">
      <el-tab-pane :label="`预警中心 ${alertTotal}`" name="alerts">
        <section class="surface">
          <div class="surface-head">
            <div><h2 class="surface-title">待处理预警</h2><p class="surface-subtitle">重复问题按业务对象和日期去重</p></div>
            <StatusBadge status="needs_review" :label="`${alertTotal} 项待处理`" />
          </div>
          <div v-loading="loading" class="alert-list">
            <article v-for="alert in alerts" :key="alert.id" :class="`alert-${alert.severity}`">
              <span class="alert-icon"><Warning v-if="alert.severity !== 'warning'" /><Bell v-else /></span>
              <div class="alert-copy">
                <div><b>{{ alert.title }}</b><StatusBadge :status="alert.severity === 'critical' ? 'blocked' : 'needs_review'" :label="alert.severity === 'critical' ? '严重' : '提醒'" /></div>
                <p>{{ alert.message }}</p>
                <small>{{ alert.entity_type }} #{{ alert.entity_id }} · {{ formatDate(alert.created_at, true) }}</small>
              </div>
              <el-button :icon="CircleCheck" @click="resolve(alert)">已处理</el-button>
            </article>
            <div v-if="!alerts.length" class="empty-hint">当前没有待处理预警。</div>
          </div>
        </section>
      </el-tab-pane>

      <el-tab-pane label="周度运行报告" name="report">
        <div class="report-toolbar">
          <el-date-picker v-model="period" type="daterange" value-format="YYYY-MM-DD" start-placeholder="开始日期" end-placeholder="结束日期" @change="loadReport" />
          <span v-if="report">统计区间 {{ formatDate(report.period_start) }} 至 {{ formatDate(report.period_end) }}</span>
        </div>
        <section v-if="report" class="metric-grid">
          <MetricCard label="新增批次" :value="report.lots_created" note="统计周期内创建" :icon="TrendCharts" />
          <MetricCard label="完成放行" :value="report.lots_released" note="含已采收和归档" :icon="CircleCheck" />
          <MetricCard label="阻断核查" :value="report.blocked_checks" note="硬性合规问题" :icon="Warning" tone="red" />
          <MetricCard label="待处理预警" :value="report.open_alerts" note="当前未关闭" :icon="Bell" tone="amber" />
        </section>
        <section v-if="report" class="surface report-panel">
          <div class="report-summary">
            <div><span>放行完成率</span><b>{{ report.completion_rate }}%</b></div>
            <div><span>检测记录</span><b>{{ report.tests_total }}</b></div>
            <div><span>检测不合格</span><b>{{ report.tests_failed }}</b></div>
            <div><span>签发合格证</span><b>{{ report.certificates_issued }}</b></div>
            <div><span>开放处置任务</span><b>{{ report.open_tasks }}</b></div>
            <div><span>逾期任务</span><b>{{ report.overdue_tasks }}</b></div>
            <div><span>可用资料</span><b>{{ report.ready_documents }}</b></div>
          </div>
        </section>
        <section class="surface export-panel">
          <div class="surface-head">
            <div><h2 class="surface-title">台账导出</h2><p class="surface-subtitle">CSV 使用 UTF-8 BOM，可直接用 Excel 打开</p></div>
            <Download />
          </div>
          <div class="export-grid">
            <el-button :loading="exporting === 'lots'" @click="download('lots', 'harvest_lots.csv')">采收批次</el-button>
            <el-button :loading="exporting === 'tasks'" @click="download('tasks', 'corrective_tasks.csv')">处置任务</el-button>
            <el-button :loading="exporting === 'tests'" @click="download('tests', 'residue_tests.csv')">检测记录</el-button>
            <el-button :loading="exporting === 'certificates'" @click="download('certificates', 'certificates.csv')">合格证台账</el-button>
            <el-button v-if="isAdmin" :loading="exporting === 'audit'" @click="download('audit', 'audit_logs.csv')">审计日志</el-button>
          </div>
        </section>
      </el-tab-pane>
    </el-tabs>
  </div>
</template>

<style scoped>
.alert-list {
  display: grid;
  gap: 9px;
  min-height: 150px;
  padding: 14px;
}
.alert-list article {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 13px;
  border: 1px solid var(--line);
  border-radius: 11px;
  background: #fff;
}
.alert-list article.alert-critical {
  border-color: #efd7d4;
  background: #fffafa;
}
.alert-icon {
  display: grid;
  width: 34px;
  height: 34px;
  flex: 0 0 auto;
  place-items: center;
  border-radius: 10px;
  color: #9b692e;
  background: #fbf2e6;
}
.alert-critical .alert-icon {
  color: #a34d48;
  background: #fbeceb;
}
.alert-icon :deep(svg) { width: 16px; }
.alert-copy { min-width: 0; flex: 1; }
.alert-copy > div { display: flex; align-items: center; gap: 8px; }
.alert-copy b { color: #34463c; font-size: 12px; }
.alert-copy p { margin: 5px 0; color: #6f7d75; font-size: 10px; line-height: 1.7; }
.alert-copy small { color: #9aa39e; font-size: 9px; }
.report-toolbar {
  display: flex;
  align-items: center;
  gap: 14px;
  margin-bottom: 14px;
}
.report-toolbar span { color: #7e8b83; font-size: 10px; }
.metric-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 14px;
}
.report-panel { padding: 20px; }
.report-summary {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
}
.report-summary div {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 14px;
  border-radius: 10px;
  background: #f6f9f7;
}
.report-summary span { color: #87938c; font-size: 10px; }
.report-summary b { color: #2e4437; font-size: 21px; }
.export-panel { overflow: hidden; }
.export-panel .surface-head :deep(svg) { color: var(--brand); width: 18px; }
.export-grid { display: flex; flex-wrap: wrap; gap: 9px; padding: 16px 20px; }
@media (max-width: 900px) {
  .metric-grid, .report-summary { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 620px) {
  .metric-grid, .report-summary { grid-template-columns: 1fr; }
  .alert-list article { align-items: flex-start; flex-wrap: wrap; }
}
</style>

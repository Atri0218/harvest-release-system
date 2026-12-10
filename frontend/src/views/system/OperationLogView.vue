<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { Download, Refresh } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import { systemApi } from '@/api'
import PageHeader from '@/components/PageHeader.vue'
import type { OperationLogRecord, OperationLogStats } from '@/types'
import { formatDate } from '@/utils/format'

const loading = ref(false)
const rows = ref<OperationLogRecord[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)
const range = ref<Date[] | null>(null)
const result = ref('')
const action = ref('')
const keyword = ref('')
const stats = ref<OperationLogStats | null>(null)
const detailVisible = ref(false)
const activeLog = ref<OperationLogRecord | null>(null)

const RESULT_LABEL: Record<string, string> = {
  success: '成功',
  denied: '被拒绝',
  failed: '失败',
}

const RESULT_TYPE: Record<string, 'success' | 'warning' | 'danger'> = {
  success: 'success',
  denied: 'warning',
  failed: 'danger',
}

function queryParams(): Record<string, unknown> {
  const params: Record<string, unknown> = {}
  if (range.value && range.value.length === 2) {
    const [start, end] = range.value
    params.start = new Date(
      start.getFullYear(), start.getMonth(), start.getDate(), 0, 0, 0,
    ).toISOString()
    params.end = new Date(
      end.getFullYear(), end.getMonth(), end.getDate(), 23, 59, 59,
    ).toISOString()
  }
  if (result.value) params.result = result.value
  if (action.value) params.action = action.value
  if (keyword.value) params.keyword = keyword.value
  return params
}

async function load() {
  loading.value = true
  try {
    const { data } = await systemApi.operationLogs({
      page: page.value,
      page_size: pageSize.value,
      ...queryParams(),
    })
    rows.value = data.items
    total.value = data.total
  } finally {
    loading.value = false
  }
}

async function loadStats() {
  const { data } = await systemApi.operationStats({ days: 7 })
  stats.value = data
}

function search() {
  page.value = 1
  void load()
  void loadStats()
}

function openDetail(row: OperationLogRecord) {
  activeLog.value = row
  detailVisible.value = true
}

async function exportCsv() {
  try {
    const { data } = await systemApi.exportOperationLogs(queryParams())
    const url = URL.createObjectURL(data)
    const link = document.createElement('a')
    link.href = url
    link.download = `操作日志-${new Date().toISOString().slice(0, 10)}.csv`
    link.click()
    URL.revokeObjectURL(url)
    ElMessage.success('已导出当前筛选结果')
  } catch {
    ElMessage.error('导出失败')
  }
}

onMounted(() => {
  void load()
  void loadStats()
})
</script>

<template>
  <div class="page-shell">
    <PageHeader
      eyebrow="OPERATION TRAIL"
      title="用户行为日志"
      description="记录写操作与关键查询：谁、从哪个 IP、对哪条路径做了什么、结果与耗时。与台账审计互补，可按 request_id 追到技术日志。"
    >
      <el-button :icon="Download" @click="exportCsv">导出 CSV</el-button>
      <el-button :icon="Refresh" :loading="loading" @click="search">刷新</el-button>
    </PageHeader>

    <section class="stat-grid">
      <div class="stat-card">
        <p class="stat-label">近 7 天操作</p>
        <p class="stat-value">{{ stats?.total ?? '—' }}</p>
        <p class="stat-hint">写操作与关键读操作</p>
      </div>
      <div class="stat-card">
        <p class="stat-label">失败 / 被拒</p>
        <p class="stat-value">{{ stats?.failed ?? '—' }}</p>
        <p class="stat-hint">
          失败率 {{ stats && stats.total ? ((stats.failed / stats.total) * 100).toFixed(1) : '0.0' }}%
        </p>
      </div>
      <div class="stat-card">
        <p class="stat-label">平均耗时</p>
        <p class="stat-value">{{ stats?.avg_ms ?? '—' }} <span class="unit">ms</span></p>
        <p class="stat-hint">含查询与写操作</p>
      </div>
      <div class="stat-card">
        <p class="stat-label">最慢动作</p>
        <p class="stat-value stat-value--small">{{ stats?.top_slow?.[0]?.action || '—' }}</p>
        <p class="stat-hint">
          {{ stats?.top_slow?.[0] ? `平均 ${Math.round(stats.top_slow[0].avg_ms)} ms` : '暂无慢请求' }}
        </p>
      </div>
    </section>

    <section class="surface">
      <div class="surface-head">
        <div>
          <h2 class="surface-title">操作流水</h2>
          <p class="surface-subtitle">共 {{ total }} 条记录</p>
        </div>
        <div class="head-tools">
          <el-date-picker
            v-model="range"
            type="daterange"
            unlink-panels
            start-placeholder="开始日期"
            end-placeholder="结束日期"
            style="width: 240px"
            @change="search"
          />
          <el-select v-model="result" clearable placeholder="全部结果" style="width: 120px" @change="search">
            <el-option value="success" label="成功" />
            <el-option value="denied" label="被拒绝" />
            <el-option value="failed" label="失败" />
          </el-select>
          <el-input v-model="action" clearable placeholder="动作，如 lot.check" style="width: 180px" @keyup.enter="search" @clear="search" />
          <el-input v-model="keyword" clearable placeholder="路径 / 用户 / request_id" style="width: 200px" @keyup.enter="search" @clear="search" />
        </div>
      </div>

      <el-table v-loading="loading" :data="rows" size="large" @row-click="openDetail">
        <el-table-column label="时间" width="150">
          <template #default="{ row }">{{ formatDate(row.created_at, true) }}</template>
        </el-table-column>
        <el-table-column label="用户" width="120">
          <template #default="{ row }">{{ row.username || '未登录' }}</template>
        </el-table-column>
        <el-table-column label="动作" width="180">
          <template #default="{ row }"><code class="action-code">{{ row.action }}</code></template>
        </el-table-column>
        <el-table-column label="请求" min-width="240">
          <template #default="{ row }">
            <span class="req-line"><b>{{ row.method }}</b> {{ row.path }}</span>
          </template>
        </el-table-column>
        <el-table-column label="结果" width="100">
          <template #default="{ row }">
            <el-tag :type="RESULT_TYPE[row.result] || 'info'" size="small" effect="plain">
              {{ RESULT_LABEL[row.result] || row.result }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="耗时" width="90">
          <template #default="{ row }">
            <span :class="['ms', row.duration_ms >= 1000 ? 'ms--slow' : '']">{{ row.duration_ms }} ms</span>
          </template>
        </el-table-column>
        <el-table-column label="来源 IP" width="130" prop="client_ip" />
      </el-table>

      <div v-if="!rows.length" class="empty-hint">当前筛选下没有记录。触发一次写操作后再刷新。</div>
      <div class="table-footer">
        <el-pagination
          background
          layout="total, prev, pager, next"
          :total="total"
          :current-page="page"
          :page-size="pageSize"
          @current-change="(value: number) => { page = value; load() }"
        />
      </div>
    </section>

    <el-drawer v-model="detailVisible" :with-header="false" size="560px">
      <div v-if="activeLog" class="detail">
        <div class="eyebrow">OPERATION DETAIL</div>
        <h2>{{ activeLog.action }}</h2>
        <p>{{ activeLog.username || '未登录' }} · {{ formatDate(activeLog.created_at, true) }}</p>

        <dl>
          <div><dt>请求</dt><dd>{{ activeLog.method }} {{ activeLog.path }}</dd></div>
          <div><dt>结果</dt><dd>{{ RESULT_LABEL[activeLog.result] || activeLog.result }}（{{ activeLog.status_code }}）</dd></div>
          <div><dt>耗时</dt><dd>{{ activeLog.duration_ms }} ms</dd></div>
          <div><dt>来源 IP</dt><dd>{{ activeLog.client_ip || '—' }}</dd></div>
          <div><dt>对象</dt><dd>{{ activeLog.entity_type || '—' }} #{{ activeLog.entity_id || '—' }}</dd></div>
          <div><dt>request_id</dt><dd class="mono">{{ activeLog.request_id || '—' }}</dd></div>
          <div v-if="activeLog.query"><dt>查询参数</dt><dd class="mono">{{ activeLog.query }}</dd></div>
        </dl>

        <h3>User Agent</h3>
        <pre>{{ activeLog.user_agent || '—' }}</pre>

        <h3>附加信息</h3>
        <pre>{{ JSON.stringify(activeLog.detail_json, null, 2) }}</pre>
      </div>
    </el-drawer>
  </div>
</template>

<style scoped>
.stat-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
  margin-bottom: 16px;
}

.stat-card {
  padding: 16px 18px;
  border: 1px solid #e8ede9;
  border-radius: 12px;
  background: #ffffff;
}

.stat-label {
  margin: 0;
  color: #8b9690;
  font-size: 10px;
  letter-spacing: 0.08em;
  text-transform: uppercase;
}

.stat-value {
  margin: 6px 0 0;
  color: #293d32;
  font-size: 24px;
  font-weight: 500;
}

.stat-value--small {
  font-size: 15px;
  line-height: 1.5;
  word-break: break-all;
}

.unit {
  color: #8b9690;
  font-size: 12px;
}

.stat-hint {
  margin: 4px 0 0;
  color: #9aa5a0;
  font-size: 10px;
}

.head-tools {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.action-code {
  padding: 3px 6px;
  border-radius: 5px;
  color: #536b5e;
  background: #f0f5f2;
  font-size: 9px;
}

.req-line {
  color: #4f6257;
  font-size: 11px;
}

.req-line b {
  margin-right: 4px;
  color: #8b9690;
  font-weight: 500;
}

.ms {
  color: #5f6e64;
  font-size: 11px;
}

.ms--slow {
  color: #b07d3a;
  font-weight: 500;
}

.table-footer {
  display: flex;
  justify-content: flex-end;
  padding: 16px 20px;
}

.detail {
  padding: 30px;
}

.detail h2 {
  margin: 8px 0 4px;
  color: #293d32;
  font-size: 23px;
}

.detail > p {
  margin: 0;
  color: #859089;
  font-size: 10px;
}

dl {
  display: grid;
  gap: 10px;
  margin: 22px 0;
  padding: 14px;
  border-radius: 10px;
  background: #f6f9f7;
}

dl div {
  display: grid;
  grid-template-columns: 82px minmax(0, 1fr);
}

dt {
  color: #8b9690;
  font-size: 10px;
}

dd {
  margin: 0;
  color: #4f6257;
  font-size: 10px;
  word-break: break-all;
}

.mono {
  font-family: "Cascadia Code", Consolas, monospace;
}

.detail h3 {
  margin: 0 0 8px;
  color: #394d41;
  font-size: 12px;
}

pre {
  padding: 13px;
  overflow: auto;
  border-radius: 9px;
  color: #5d6e64;
  background: #f5f7f5;
  font: 10px/1.7 "Cascadia Code", Consolas, monospace;
  white-space: pre-wrap;
  word-break: break-all;
}

@media (max-width: 1100px) {
  .stat-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { Refresh } from '@element-plus/icons-vue'
import { operationApi } from '@/api'
import PageHeader from '@/components/PageHeader.vue'
import type { AuditLogRecord } from '@/types'
import { formatDate } from '@/utils/format'

const loading = ref(false)
const rows = ref<AuditLogRecord[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)
const action = ref('')
const detailVisible = ref(false)
const activeLog = ref<AuditLogRecord | null>(null)

async function load() {
  loading.value = true
  try {
    const { data } = await operationApi.auditLogs({
      page: page.value,
      page_size: pageSize.value,
      action: action.value || undefined,
    })
    rows.value = data.items
    total.value = data.total
  } finally {
    loading.value = false
  }
}

function openDetail(row: AuditLogRecord) {
  activeLog.value = row
  detailVisible.value = true
}

onMounted(load)
</script>

<template>
  <div class="page-shell">
    <PageHeader
      eyebrow="AUDIT TRAIL"
      title="审计日志"
      description="业务写操作、人工决定和系统配置变更只追加保存，便于责任追溯。"
    >
      <el-button :icon="Refresh" :loading="loading" @click="load">刷新</el-button>
    </PageHeader>

    <section class="surface">
      <div class="surface-head">
        <div>
          <h2 class="surface-title">审计日志</h2>
          <p class="surface-subtitle">共 {{ total }} 条操作记录</p>
        </div>
        <el-input v-model="action" clearable placeholder="按操作类型筛选" style="width: 190px" @keyup.enter="load" @clear="load" />
      </div>
      <el-table v-loading="loading" :data="rows" size="large" @row-click="openDetail">
        <el-table-column label="时间" width="170">
          <template #default="{ row }">{{ formatDate(row.created_at, true) }}</template>
        </el-table-column>
        <el-table-column label="操作人" width="130" prop="username" />
        <el-table-column label="操作" width="150">
          <template #default="{ row }"><code class="action-code">{{ row.action }}</code></template>
        </el-table-column>
        <el-table-column label="对象" min-width="200">
          <template #default="{ row }">{{ row.entity_type }} #{{ row.entity_id || '—' }}</template>
        </el-table-column>
        <el-table-column label="Trace" min-width="220">
          <template #default="{ row }"><span class="muted">{{ row.trace_id || '—' }}</span></template>
        </el-table-column>
      </el-table>
      <div v-if="!rows.length" class="empty-hint">暂无审计记录。</div>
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
        <div class="eyebrow">AUDIT DETAIL</div>
        <h2>{{ activeLog.action }}</h2>
        <p>{{ activeLog.username }} · {{ formatDate(activeLog.created_at, true) }}</p>
        <dl>
          <div><dt>对象</dt><dd>{{ activeLog.entity_type }} #{{ activeLog.entity_id }}</dd></div>
          <div><dt>Trace</dt><dd>{{ activeLog.trace_id || '—' }}</dd></div>
        </dl>
        <h3>操作详情</h3>
        <pre>{{ JSON.stringify(activeLog.detail_json, null, 2) }}</pre>
      </div>
    </el-drawer>
  </div>
</template>

<style scoped>
.action-code {
  padding: 3px 6px;
  border-radius: 5px;
  color: #536b5e;
  background: #f0f5f2;
  font-size: 9px;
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
  grid-template-columns: 70px minmax(0, 1fr);
}

dt {
  color: #8b9690;
  font-size: 10px;
}

dd {
  margin: 0;
  color: #4f6257;
  font-size: 10px;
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
}
</style>

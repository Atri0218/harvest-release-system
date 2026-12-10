<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { Promotion, Refresh, VideoPlay } from '@element-plus/icons-vue'
import { agentApi } from '@/api'
import PageHeader from '@/components/PageHeader.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import type { AgentRun } from '@/types'
import { formatDate, formatDuration } from '@/utils/format'

const loading = ref(false)
const running = ref(false)
const runs = ref<AgentRun[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)
const taskDialog = ref(false)
const task = ref('')
const detailVisible = ref(false)
const activeRun = ref<AgentRun | null>(null)

async function load() {
  loading.value = true
  try {
    const { data } = await agentApi.runs({ page: page.value, page_size: pageSize.value })
    runs.value = data.items
    total.value = data.total
  } finally {
    loading.value = false
  }
}

async function startRun() {
  if (!task.value.trim()) {
    ElMessage.warning('请输入复核任务')
    return
  }
  running.value = true
  try {
    const { data } = await agentApi.run(task.value.trim())
    taskDialog.value = false
    task.value = ''
    activeRun.value = data
    detailVisible.value = true
    await load()
  } finally {
    running.value = false
  }
}

async function openDetail(row: AgentRun) {
  const { data } = await agentApi.runDetail(row.id)
  activeRun.value = data
  detailVisible.value = true
}

function runDuration(run: AgentRun) {
  if (!run.ended_at) return null
  return new Date(run.ended_at).getTime() - new Date(run.started_at).getTime()
}

onMounted(load)
</script>

<template>
  <div class="page-shell">
    <PageHeader
      eyebrow="AUDITABLE EXECUTION"
      title="Agent 运行记录"
      description="查看模型选择了哪一步、调用了什么工具、传递的脱敏参数、真实结果和终止原因。"
    >
      <el-button :icon="Refresh" :loading="loading" @click="load">刷新</el-button>
      <el-button type="primary" :icon="Promotion" @click="taskDialog = true">发起复核任务</el-button>
    </PageHeader>

    <section class="surface">
      <div class="surface-head">
        <div>
          <h2 class="surface-title">运行历史</h2>
          <p class="surface-subtitle">本地记录独立可用，不依赖外部 Trace 平台</p>
        </div>
        <span class="muted">{{ total }} 次运行</span>
      </div>
      <el-table v-loading="loading" :data="runs" size="large">
        <el-table-column label="任务" min-width="330">
          <template #default="{ row }">
            <div class="task-cell">
              <b>{{ row.task }}</b>
              <span>#{{ row.id }} · {{ formatDate(row.started_at, true) }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="108">
          <template #default="{ row }"><StatusBadge :status="row.status" /></template>
        </el-table-column>
        <el-table-column label="步骤" width="86">
          <template #default="{ row }">{{ row.steps_count }}</template>
        </el-table-column>
        <el-table-column label="耗时" width="106">
          <template #default="{ row }">{{ formatDuration(runDuration(row)) }}</template>
        </el-table-column>
        <el-table-column label="终止原因" width="160">
          <template #default="{ row }">
            <code class="reason-code">{{ row.finish_reason || '—' }}</code>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="84">
          <template #default="{ row }">
            <el-button link type="primary" @click="openDetail(row)">详情</el-button>
          </template>
        </el-table-column>
      </el-table>
      <div v-if="!runs.length" class="empty-hint">
        暂无 Agent 运行。发起一个复合问题后，工具与证据步骤会记录在这里。
      </div>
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

    <el-dialog v-model="taskDialog" title="发起 Agent 复核任务" width="580px">
      <div class="task-intro">
        Agent 可查询批次、检索制度、查询登记证和执行日期计算。所有业务写操作和人工决定均被禁止。
      </div>
      <el-input
        v-model="task"
        type="textarea"
        :rows="4"
        maxlength="4000"
        show-word-limit
        placeholder="例如：查询批次 H-20261107-001 为什么被拦，并查制度说明如何处理"
      />
      <template #footer>
        <el-button @click="taskDialog = false">取消</el-button>
        <el-button type="primary" :icon="VideoPlay" :loading="running" @click="startRun">
          开始执行
        </el-button>
      </template>
    </el-dialog>

    <el-drawer v-model="detailVisible" :with-header="false" size="760px">
      <div v-if="activeRun" class="run-detail">
        <div class="drawer-heading">
          <div>
            <div class="eyebrow">AGENT TRACE</div>
            <h2>运行 #{{ activeRun.id }}</h2>
            <p>{{ activeRun.task }}</p>
          </div>
          <StatusBadge :status="activeRun.status" />
        </div>
        <div class="run-meta">
          <span>步骤 <b>{{ activeRun.steps_count }}</b></span>
          <span>耗时 <b>{{ formatDuration(runDuration(activeRun)) }}</b></span>
          <span>Token <b>{{ activeRun.total_tokens }}</b></span>
          <span>终止 <b>{{ activeRun.finish_reason }}</b></span>
        </div>
        <div class="answer-block">{{ activeRun.answer || '本次运行未形成最终回答。' }}</div>
        <h3>执行步骤</h3>
        <div class="timeline">
          <article v-for="step in activeRun.steps" :key="step.id">
            <span class="timeline__no">{{ step.step_no }}</span>
            <div class="timeline__body">
              <div class="timeline__head">
                <b>{{ step.agent_name }}</b>
                <StatusBadge :status="step.status" />
              </div>
              <p>{{ step.decision }}</p>
              <div v-if="step.tool_name" class="tool-name">{{ step.tool_name }}</div>
              <el-collapse v-if="step.arguments_json && Object.keys(step.arguments_json).length">
                <el-collapse-item title="查看脱敏参数与结果摘要">
                  <pre>{{ JSON.stringify(step.arguments_json, null, 2) }}</pre>
                  <pre>{{ step.result_summary }}</pre>
                </el-collapse-item>
              </el-collapse>
            </div>
          </article>
        </div>
      </div>
    </el-drawer>
  </div>
</template>

<style scoped>
.task-cell {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.task-cell b {
  overflow: hidden;
  color: #304238;
  font-size: 12px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.task-cell span {
  color: #8f9993;
  font-size: 9px;
}

.reason-code {
  padding: 3px 6px;
  border-radius: 5px;
  color: #68776f;
  background: #f2f5f3;
  font-size: 9px;
}

.table-footer {
  display: flex;
  justify-content: flex-end;
  padding: 16px 20px;
}

.task-intro {
  margin-bottom: 14px;
  padding: 11px 13px;
  border-radius: 9px;
  color: #6a786f;
  background: #f5f8f6;
  font-size: 10px;
  line-height: 1.7;
}

.run-detail {
  padding: 30px;
}

.drawer-heading {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
}

.drawer-heading h2 {
  margin: 7px 0 5px;
  color: #263a30;
  font-size: 22px;
}

.drawer-heading p {
  max-width: 600px;
  margin: 0;
  color: #849089;
  font-size: 11px;
  line-height: 1.6;
}

.run-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 9px;
  margin: 20px 0;
}

.run-meta span {
  padding: 6px 9px;
  border-radius: 7px;
  color: #819087;
  background: #f3f6f4;
  font-size: 9px;
}

.run-meta b {
  color: #405247;
}

.answer-block {
  padding: 16px;
  border: 1px solid #dfe8e2;
  border-radius: 12px;
  color: #3c4e43;
  background: #f8faf9;
  font-size: 12px;
  line-height: 1.8;
  white-space: pre-wrap;
}

.run-detail h3 {
  margin: 24px 0 14px;
  color: #35483d;
  font-size: 13px;
}

.timeline {
  display: grid;
  gap: 14px;
}

.timeline article {
  display: flex;
  gap: 11px;
}

.timeline__no {
  display: grid;
  width: 26px;
  height: 26px;
  flex: 0 0 auto;
  place-items: center;
  border-radius: 50%;
  color: var(--brand);
  background: var(--brand-soft);
  font-size: 9px;
  font-weight: 700;
}

.timeline__body {
  min-width: 0;
  flex: 1;
  padding: 12px;
  border: 1px solid var(--line);
  border-radius: 10px;
}

.timeline__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.timeline__head b {
  color: #3a4d42;
  font-size: 11px;
}

.timeline__body p {
  margin: 6px 0;
  color: #7a867f;
  font-size: 10px;
}

.tool-name {
  display: inline-block;
  padding: 3px 6px;
  border-radius: 5px;
  color: var(--brand);
  background: #eef5f1;
  font: 9px "Cascadia Code", Consolas, monospace;
}

pre {
  max-height: 180px;
  margin: 6px 0;
  padding: 9px;
  overflow: auto;
  border-radius: 7px;
  color: #64726a;
  background: #f5f7f5;
  font: 9px/1.6 "Cascadia Code", Consolas, monospace;
  white-space: pre-wrap;
}
</style>

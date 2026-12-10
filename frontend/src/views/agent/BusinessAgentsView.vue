<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Cpu, Link, Refresh, Promotion, Download, Check, RefreshLeft, Microphone } from '@element-plus/icons-vue'
import {
  agentPlatformApi,
  type AgentDef,
  type AgentRunResult,
  type PendingAction,
  type PlatformHealth,
} from '@/api/agentPlatform'
import PageHeader from '@/components/PageHeader.vue'
import { useSpeechInput } from '@/composables/useSpeechInput'
import { formatDate } from '@/utils/format'

const route = useRoute()
const loading = ref(false)
const running = ref(false)
const agents = ref<AgentDef[]>([])
const health = ref<PlatformHealth | null>(null)
const activeKey = ref<string>('')
const task = ref('')
const result = ref<AgentRunResult | null>(null)
const runs = ref<AgentRunResult[]>([])
const pending = ref<PendingAction[]>([])

const activeAgent = computed(() => agents.value.find((a) => a.key === activeKey.value) || null)
const downloadFilename = computed(() => {
  if (result.value?.report_file) return result.value.report_file
  const path = result.value?.download_path
  return path ? decodeURIComponent(path.split('/').pop() || '') : ''
})
const downloadLabel = computed(() => {
  if (result.value?.skill === 'traceability') return '下载客户追溯材料'
  if (result.value?.skill === 'blocked_lots') return '下载采收阻断清单'
  return '下载报告'
})

// 语音录入：识别结果直接写回输入框，原文仍由后端做药名归一化，前端不做业务纠错
const {
  supported: speechSupported,
  blocked: speechBlocked,
  listening: speechListening,
  error: speechError,
  interim: speechInterim,
  toggle: toggleSpeech,
  stop: stopSpeech,
  reset: resetSpeech,
} = useSpeechInput({
  lang: 'zh-CN',
  maxSeconds: 60,
  onText: (text) => {
    task.value = text
  },
})

function toggleMic() {
  if (running.value) return
  toggleSpeech(task.value)
}

async function loadBase() {
  loading.value = true
  try {
    const [catalog, healthRes, runsRes] = await Promise.all([
      agentPlatformApi.catalog(),
      agentPlatformApi.health(),
      agentPlatformApi.runs({ page: 1, page_size: 8 }),
    ])
    agents.value = catalog.data
    health.value = healthRes.data
    runs.value = runsRes.data.items
    if (!activeKey.value && agents.value.length) {
      activeKey.value = agents.value[0].key
    }
  } finally {
    loading.value = false
  }
}

async function loadPending() {
  const { data } = await agentPlatformApi.pending('pending')
  pending.value = data
}

function selectAgent(key: string) {
  activeKey.value = key
  result.value = null
  task.value = ''
  stopSpeech()
  resetSpeech()
}

function useExample(text: string) {
  task.value = text
}

async function runTask() {
  if (!activeAgent.value) return
  if (!task.value.trim()) {
    ElMessage.warning('请输入任务描述')
    return
  }
  stopSpeech()
  running.value = true
  result.value = null
  try {
    const { data } = await agentPlatformApi.run(activeAgent.value.key, task.value.trim())
    result.value = data
    await Promise.all([loadPending(), loadBase()])
  } finally {
    running.value = false
  }
}

async function confirmAction(item: PendingAction) {
  await ElMessageBox.confirm('确认后才会真正写入业务库，可在执行后撤销。', '确认执行', {
    confirmButtonText: '确认写入',
    cancelButtonText: '取消',
    type: 'warning',
  })
  const { data } = await agentPlatformApi.confirm(item.token)
  ElMessage.success(data.message)
  await Promise.all([loadPending(), refreshResult()])
}

async function undoAction(item: PendingAction) {
  const { data } = await agentPlatformApi.undo(item.token)
  ElMessage.success(data.message)
  await Promise.all([loadPending(), refreshResult()])
}

async function refreshResult() {
  if (!result.value) return
  const { data } = await agentPlatformApi.runDetail(result.value.id)
  result.value = data
}

async function downloadReport() {
  if (!downloadFilename.value) return
  const { data } = await agentPlatformApi.download(downloadFilename.value)
  const url = URL.createObjectURL(data)
  const link = document.createElement('a')
  link.href = url
  link.download = downloadFilename.value
  link.click()
  URL.revokeObjectURL(url)
}

async function openRun(row: AgentRunResult) {
  const { data } = await agentPlatformApi.runDetail(row.id)
  result.value = data
  const agent = agents.value.find((a) => a.architecture === architectureOf(data.agent_type))
  if (agent) activeKey.value = agent.key
  task.value = data.task
}

function architectureOf(agentType: string) {
  if (agentType === 'harvest_forecast') return 'Rules + ReAct'
  if (agentType === 'weather_risk') return 'Weather API + Rules + ReAct'
  if (agentType === 'field_entry') return 'ReAct + Rules'
  if (agentType === 'react') return 'ReAct'
  if (agentType === 'plan_execute') return 'Plan & Execute'
  return 'Router + Skill'
}

function stepTagType(status: string) {
  if (status === 'ok') return 'success'
  if (status === 'pending') return 'warning'
  if (status === 'decision') return 'info'
  return 'danger'
}

function stepLabel(status: string) {
  if (status === 'ok') return '执行成功'
  if (status === 'pending') return '待确认'
  if (status === 'decision') return '模型决策'
  if (status === 'denied') return '已拦截'
  return '失败'
}

const pendingOfResult = computed(() => result.value?.pending_actions || [])

onMounted(async () => {
  await loadBase()
  const requestedAgent = String(route.query.agent || '')
  if (agents.value.some((item) => item.key === requestedAgent)) {
    activeKey.value = requestedAgent
  }
  if (requestedAgent === 'harvest' && route.query.action === 'create_lot') {
    const plotCode = String(route.query.plot_code || '')
    const cropName = String(route.query.crop_name || '')
    const cycleId = String(route.query.cycle_id || '')
    const plannedDate = String(route.query.planned_date || '')
    task.value = [
      `请为地块 ${plotCode} 的${cropName}创建采收批次草稿`,
      cycleId ? `茬口ID为 ${cycleId}` : '',
      plannedDate ? `计划采收日为 ${plannedDate}` : '请根据预测结果建议计划采收日',
    ]
      .filter(Boolean)
      .join('，')
  }
  await loadPending()
})
</script>

<template>
  <div class="page">
    <PageHeader title="业务智能体" description="三个能真正办事的智能体：采收预测上报、天气风险研判、日常事务与客户索证追溯">
      <template #actions>
        <div class="health">
          <el-tag :type="health?.mcp.ok ? 'success' : 'danger'" effect="plain" size="small">
            MCP {{ health?.mcp.ok ? `${health.mcp.tools.length} 个工具` : '不可用' }}
          </el-tag>
          <el-tag :type="health?.dify.ok ? 'success' : 'warning'" effect="plain" size="small">
            Dify {{ health?.dify.ok ? '已接入' : '未接入' }}
          </el-tag>
          <el-tag :type="health?.langsmith.ok ? 'success' : 'info'" effect="plain" size="small">
            Trace {{ health?.langsmith.ok ? '已开启' : '未开启' }}
          </el-tag>
          <el-button :icon="Refresh" size="small" @click="loadBase()">刷新</el-button>
        </div>
      </template>
    </PageHeader>

    <div class="agent-grid" v-loading="loading">
      <section class="agent-list">
        <article
          v-for="agent in agents"
          :key="agent.key"
          class="agent-card"
          :class="{ active: agent.key === activeKey }"
          @click="selectAgent(agent.key)"
        >
          <header>
            <div class="agent-name">
              <el-icon><Cpu /></el-icon>
              <span>{{ agent.name }}</span>
            </div>
            <el-tag size="small" effect="dark">{{ agent.architecture }}</el-tag>
          </header>
          <p class="agent-summary">{{ agent.summary }}</p>
          <p class="agent-arch">{{ agent.architecture_note }}</p>
          <div class="agent-meta">
            <span>工具 {{ agent.tools.length }}</span>
            <span v-if="agent.skills">Skill {{ agent.skills.length }}</span>
            <span>{{ agent.capabilities.length }} 项能力</span>
          </div>
        </article>
      </section>

      <section class="console">
        <div v-if="activeAgent" class="console-inner">
          <header class="console-head">
            <div>
              <h3>{{ activeAgent.name }}</h3>
              <p class="sub">{{ activeAgent.summary }}</p>
            </div>
            <el-tag effect="plain">{{ activeAgent.architecture }}</el-tag>
          </header>

          <div class="cap-row">
            <el-tag
              v-for="cap in activeAgent.capabilities"
              :key="cap"
              size="small"
              effect="plain"
              class="cap-tag"
            >
              {{ cap }}
            </el-tag>
          </div>

          <div v-if="activeAgent.skills" class="skill-row">
            <div v-for="skill in activeAgent.skills" :key="skill.key" class="skill-card">
              <div class="skill-title">{{ skill.title }}</div>
              <div class="skill-desc">{{ skill.desc }}</div>
              <div class="skill-scope">知识范围：{{ skill.knowledge }}</div>
              <div class="skill-tools">{{ skill.tools.length }} 个工具</div>
            </div>
          </div>

          <div class="examples">
            <span class="label">试试：</span>
            <el-tag
              v-for="example in activeAgent.examples"
              :key="example"
              class="example-tag"
              effect="plain"
              @click="useExample(example)"
            >
              {{ example }}
            </el-tag>
          </div>

          <div class="input-panel">
            <div class="input-head">
              <span class="input-label">任务描述</span>
              <el-tooltip
                placement="top"
                :disabled="!speechBlocked && speechSupported"
                :content="speechBlocked || '把要说的话直接讲出来，识别结果会填进下方输入框'"
              >
                <el-button
                  size="small"
                  :type="speechListening ? 'danger' : 'default'"
                  :icon="Microphone"
                  :disabled="!speechSupported || Boolean(speechBlocked) || running"
                  @click="toggleMic"
                >
                  {{ speechListening ? '停止聆听' : '语音录入' }}
                </el-button>
              </el-tooltip>
              <span v-if="speechListening" class="listening">
                正在聆听…<em v-if="speechInterim">{{ speechInterim }}</em>
              </span>
              <span v-else-if="speechBlocked" class="mic-blocked">{{ speechBlocked }}</span>
            </div>

            <el-input
              v-model="task"
              type="textarea"
              :rows="3"
              maxlength="500"
              show-word-limit
              placeholder="用一句话描述你要办的事，例如：A3-03 黄瓜，2026-11-09 打了吡虫啉 20ml/亩"
            />

            <div v-if="speechError" class="mic-error">
              <span class="mic-error-msg">{{ speechError.message }}</span>
              <span class="mic-error-hint">{{ speechError.hint }}</span>
              <el-button link size="small" @click="resetSpeech">知道了</el-button>
            </div>
          </div>
          <div class="run-bar">
            <el-button type="primary" :icon="Promotion" :loading="running" @click="runTask">
              运行智能体
            </el-button>
            <span class="hint">
              工具调用上限 {{ health?.limits.max_tool_calls ?? 5 }} 次 · 单次超时
              {{ health?.limits.tool_timeout_seconds ?? 8 }}s
            </span>
          </div>

          <div v-if="result" class="result">
            <div class="result-head">
              <el-tag :type="result.status === 'succeeded' ? 'success' : 'danger'" effect="dark">
                {{ result.status }}
              </el-tag>
              <span class="meta">结束原因：{{ result.finish_reason }}</span>
              <span class="meta">步数 {{ result.steps_count }}</span>
              <span class="meta" v-if="result.total_tokens">tokens {{ result.total_tokens }}</span>
              <a v-if="result.trace_url" :href="result.trace_url" target="_blank" class="trace">
                <el-icon><Link /></el-icon> LangSmith Trace
              </a>
            </div>

            <div v-if="result.skill" class="route-line">
              路由结果：<strong>{{ result.skill_title }}</strong>
              <span v-if="result.reason">（{{ result.reason }}）</span>
            </div>

            <div v-if="pendingOfResult.length" class="pending-box">
              <div class="pending-title">待确认操作 · 尚未写入</div>
              <div v-for="item in pendingOfResult" :key="item.token" class="pending-item">
                <pre class="preview">{{ JSON.stringify(item.preview, null, 2) }}</pre>
                <div class="pending-actions">
                  <el-button
                    v-if="item.status === 'pending'"
                    type="primary"
                    size="small"
                    :icon="Check"
                    @click="confirmAction(item)"
                  >
                    确认写入
                  </el-button>
                  <el-button
                    v-if="item.status === 'executed'"
                    size="small"
                    :icon="RefreshLeft"
                    @click="undoAction(item)"
                  >
                    撤销
                  </el-button>
                  <el-tag size="small" effect="plain">{{ item.status }}</el-tag>
                </div>
              </div>
            </div>

            <div v-if="downloadFilename" class="report-bar">
              <el-button type="primary" :icon="Download" size="small" @click="downloadReport">
                {{ downloadLabel }}
                {{ downloadFilename }}
              </el-button>
            </div>

            <div class="answer">
              <pre>{{ result.answer }}</pre>
            </div>

            <div class="steps">
              <div class="steps-title">执行轨迹</div>
              <el-timeline>
                <el-timeline-item
                  v-for="step in result.steps"
                  :key="step.step_no"
                  :type="stepTagType(step.status)"
                  :timestamp="`#${step.step_no} · ${step.agent_name}`"
                >
                  <div class="step-body">
                    <el-tag size="small" :type="stepTagType(step.status)" effect="plain">
                      {{ stepLabel(step.status) }}
                    </el-tag>
                    <span v-if="step.tool_name" class="tool">{{ step.tool_name }}</span>
                    <span v-if="step.arguments && Object.keys(step.arguments).length" class="args">
                      {{ JSON.stringify(step.arguments) }}
                    </span>
                    <p v-if="step.decision" class="decision">{{ step.decision }}</p>
                    <p v-if="step.result_summary" class="summary">{{ step.result_summary }}</p>
                    <p v-if="step.error_code" class="error">{{ step.error_code }}</p>
                  </div>
                </el-timeline-item>
              </el-timeline>
            </div>
          </div>
        </div>
      </section>
    </div>

    <section class="recent">
      <div class="recent-head">
        <h3>最近运行</h3>
        <div class="pending-count" v-if="pending.length">
          有 {{ pending.length }} 个待确认操作
        </div>
      </div>
      <el-table :data="runs" size="small" empty-text="还没有运行记录">
        <el-table-column prop="id" label="#" width="70" />
        <el-table-column prop="task" label="任务" min-width="260" show-overflow-tooltip />
        <el-table-column label="架构" width="140">
          <template #default="{ row }">{{ architectureOf(row.agent_type) }}</template>
        </el-table-column>
        <el-table-column prop="status" label="状态" width="100" />
        <el-table-column prop="finish_reason" label="结束原因" width="150" />
        <el-table-column prop="steps_count" label="步数" width="80" />
        <el-table-column label="开始时间" width="170">
          <template #default="{ row }">{{ formatDate(row.started_at) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="100">
          <template #default="{ row }">
            <el-button link type="primary" @click="openRun(row)">查看</el-button>
          </template>
        </el-table-column>
      </el-table>
    </section>
  </div>
</template>

<style scoped>
.page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.health {
  display: flex;
  align-items: center;
  gap: 8px;
}
.agent-grid {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.agent-list {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
  align-items: stretch;
}
.agent-card {
  display: flex;
  flex-direction: column;
  background: #fff;
  border: 1px solid #e4e7ed;
  border-radius: 10px;
  padding: 14px 16px;
  cursor: pointer;
  transition: border-color 0.2s, box-shadow 0.2s;
}
.agent-card:hover {
  border-color: #a8c7a3;
}
.agent-card.active {
  border-color: #7aa874;
  box-shadow: 0 2px 10px rgba(122, 168, 116, 0.15);
}
.agent-card header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 8px;
}
.agent-name {
  display: flex;
  align-items: center;
  gap: 6px;
  font-weight: 600;
  color: #303133;
}
.agent-summary {
  margin: 0 0 6px;
  font-size: 13px;
  color: #606266;
  line-height: 1.6;
}
.agent-arch {
  margin: 0 0 10px;
  font-size: 12px;
  color: #909399;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.agent-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  margin-top: auto;
  padding-top: 8px;
  font-size: 12px;
  color: #7aa874;
  border-top: 1px dashed #f0f2f0;
}
.cap-row {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: 14px;
}
.cap-tag {
  color: #4f6b4a;
  border-color: #d8e2d6;
  background: #fafcf9;
}
.console {
  background: #fff;
  border: 1px solid #e4e7ed;
  border-radius: 10px;
  padding: 18px 20px;
  min-height: 420px;
}
.console-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  margin-bottom: 12px;
}
.console-head h3 {
  margin: 0 0 4px;
  font-size: 16px;
  color: #303133;
}
.sub {
  margin: 0;
  font-size: 13px;
  color: #909399;
}
.skill-row {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
  margin-bottom: 14px;
}
.skill-card {
  border: 1px dashed #d8e2d6;
  border-radius: 8px;
  padding: 10px 12px;
  background: #fafcf9;
}
.skill-title {
  font-weight: 600;
  font-size: 13px;
  color: #4f6b4a;
  margin-bottom: 4px;
}
.skill-desc {
  font-size: 12px;
  color: #606266;
  line-height: 1.6;
}
.skill-scope {
  margin-top: 6px;
  font-size: 11px;
  color: #909399;
}
.skill-tools {
  margin-top: 4px;
  font-size: 11px;
  color: #7aa874;
}
.examples {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-bottom: 12px;
}
.label {
  font-size: 12px;
  color: #909399;
}
.example-tag {
  cursor: pointer;
}
.input-panel {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.input-head {
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 12px;
  color: #909399;
}
.input-label {
  font-size: 12px;
  color: #909399;
}
.listening {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: #a3403d;
}
.listening em {
  font-style: normal;
  color: #c0c4cc;
}
.mic-blocked {
  color: #b88230;
}
.mic-error {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 12px;
  border: 1px solid #f3d6d5;
  border-radius: 8px;
  background: #fdf6f5;
  font-size: 12px;
}
.mic-error-msg {
  color: #a3403d;
  font-weight: 500;
}
.mic-error-hint {
  color: #909399;
  flex: 1;
}
.run-bar {
  display: flex;
  align-items: center;
  gap: 12px;
  margin: 12px 0;
}
.hint {
  font-size: 12px;
  color: #c0c4cc;
}
.result {
  margin-top: 8px;
  border-top: 1px solid #f0f0f0;
  padding-top: 14px;
}
.result-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px;
  margin-bottom: 10px;
}
.meta {
  font-size: 12px;
  color: #909399;
}
.trace {
  font-size: 12px;
  color: #7aa874;
  display: inline-flex;
  align-items: center;
  gap: 4px;
  text-decoration: none;
}
.route-line {
  font-size: 13px;
  color: #606266;
  background: #f6faf4;
  border-left: 3px solid #7aa874;
  padding: 8px 12px;
  border-radius: 4px;
  margin-bottom: 10px;
}
.pending-box {
  border: 1px solid #f0d9a8;
  background: #fffbf0;
  border-radius: 8px;
  padding: 12px 14px;
  margin-bottom: 12px;
}
.pending-title {
  font-weight: 600;
  color: #b88230;
  font-size: 13px;
  margin-bottom: 8px;
}
.preview {
  margin: 0 0 8px;
  font-size: 12px;
  color: #606266;
  white-space: pre-wrap;
  word-break: break-all;
  max-height: 220px;
  overflow: auto;
}
.pending-actions {
  display: flex;
  align-items: center;
  gap: 10px;
}
.report-bar {
  margin-bottom: 12px;
}
.answer {
  background: #fafafa;
  border-radius: 8px;
  padding: 14px 16px;
  margin-bottom: 14px;
}
.answer pre {
  margin: 0;
  white-space: pre-wrap;
  word-break: break-word;
  font-family: inherit;
  font-size: 13px;
  line-height: 1.8;
  color: #303133;
}
.steps-title {
  font-weight: 600;
  font-size: 13px;
  color: #303133;
  margin-bottom: 10px;
}
.step-body {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}
.tool {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 12px;
  color: #4f6b4a;
}
.args {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 11px;
  color: #909399;
  max-width: 420px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.decision {
  width: 100%;
  margin: 4px 0 0;
  font-size: 12px;
  color: #606266;
}
.summary {
  width: 100%;
  margin: 2px 0 0;
  font-size: 12px;
  color: #909399;
}
.error {
  width: 100%;
  margin: 2px 0 0;
  font-size: 12px;
  color: #f56c6c;
}
.recent {
  background: #fff;
  border: 1px solid #e4e7ed;
  border-radius: 10px;
  padding: 16px 20px;
}
.recent-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 10px;
}
.recent-head h3 {
  margin: 0;
  font-size: 15px;
  color: #303133;
}
.pending-count {
  font-size: 12px;
  color: #b88230;
}
@media (max-width: 1200px) {
  .agent-list {
    grid-template-columns: 1fr;
  }
  .skill-row {
    grid-template-columns: 1fr;
  }
}
</style>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import type { FormInstance } from 'element-plus'
import { DataAnalysis, Plus, Refresh, VideoPlay } from '@element-plus/icons-vue'
import { evaluationApi } from '@/api'
import PageHeader from '@/components/PageHeader.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { useAuthStore } from '@/stores/auth'
import type { EvalCase, EvalResult, EvalRun } from '@/types'
import { formatDate, formatDuration } from '@/utils/format'

const auth = useAuthStore()
const activeTab = ref('cases')
const loading = ref(false)
const cases = ref<EvalCase[]>([])
const runs = ref<EvalRun[]>([])
const selectedCases = ref<number[]>([])
const runName = ref('')
const running = ref(false)
const caseDialog = ref(false)
const editingId = ref<number | null>(null)
const caseFormRef = ref<FormInstance>()
const caseForm = reactive({
  name: '',
  question: '',
  retrieval_type: 'unrestricted',
  min_chunks: 1,
  min_documents: 1,
  reference_answer: '',
  expected_files_text: '',
  forbidden_phrases_text: '',
  enabled: true,
})
const detailVisible = ref(false)
const runDetail = ref<EvalRun | null>(null)
const compareRunId = ref<number | null>(null)
const comparisonRun = ref<EvalRun | null>(null)
const selectedResult = ref<EvalResult | null>(null)
const resultDrawer = ref(false)
const reviewForm = reactive({
  judgement: 'pending',
  note: '',
})

const enabledCases = computed(() => cases.value.filter((item) => item.enabled))
const selectionLabel = computed(() => selectedCases.value.length || enabledCases.value.length)
const canManageCases = computed(() => ['admin', 'data_steward'].includes(auth.user?.role || ''))
const canRun = computed(() => ['admin', 'qc', 'data_steward'].includes(auth.user?.role || ''))
const canReview = computed(() => ['admin', 'qc', 'data_steward'].includes(auth.user?.role || ''))

async function load() {
  loading.value = true
  try {
    const [caseResult, runResult] = await Promise.all([
      evaluationApi.cases({ page: 1, page_size: 100 }),
      evaluationApi.runs({ page: 1, page_size: 100 }),
    ])
    cases.value = caseResult.data.items
    runs.value = runResult.data.items
  } finally {
    loading.value = false
  }
}

function resetCaseForm() {
  editingId.value = null
  Object.assign(caseForm, {
    name: '',
    question: '',
    retrieval_type: 'unrestricted',
    min_chunks: 1,
    min_documents: 1,
    reference_answer: '',
    expected_files_text: '',
    forbidden_phrases_text: '',
    enabled: true,
  })
}

function openCreate() {
  resetCaseForm()
  caseDialog.value = true
}

function openEdit(row: EvalCase) {
  editingId.value = row.id
  Object.assign(caseForm, {
    name: row.name,
    question: row.question,
    retrieval_type: row.retrieval_type,
    min_chunks: row.min_chunks,
    min_documents: row.min_documents,
    reference_answer: row.reference_answer || '',
    expected_files_text: (row.expected_files || []).join('\n'),
    forbidden_phrases_text: (row.forbidden_phrases || []).join('\n'),
    enabled: row.enabled,
  })
  caseDialog.value = true
}

async function saveCase() {
  if (!caseForm.name.trim() || !caseForm.question.trim()) {
    ElMessage.warning('请填写用例名称和评估问题')
    return
  }
  const payload = {
    name: caseForm.name.trim(),
    question: caseForm.question.trim(),
    retrieval_type: caseForm.retrieval_type,
    min_chunks: caseForm.min_chunks,
    min_documents: caseForm.min_documents,
    reference_answer: caseForm.reference_answer || null,
    expected_files: caseForm.expected_files_text
      .split('\n')
      .map((item) => item.trim())
      .filter(Boolean),
    forbidden_phrases: caseForm.forbidden_phrases_text
      .split('\n')
      .map((item) => item.trim())
      .filter(Boolean),
    enabled: caseForm.enabled,
  }
  if (editingId.value) {
    await evaluationApi.updateCase(editingId.value, payload)
  } else {
    await evaluationApi.createCase(payload)
  }
  ElMessage.success(editingId.value ? '用例已更新' : '用例已创建')
  caseDialog.value = false
  await load()
}

async function removeCase(row: EvalCase) {
  await ElMessageBox.confirm(`删除评估用例“${row.name}”？`, '删除用例', {
    type: 'warning',
    confirmButtonText: '删除',
    cancelButtonText: '取消',
  })
  await evaluationApi.removeCase(row.id)
  ElMessage.success('用例已删除')
  await load()
}

async function importDefaults() {
  const { data } = await evaluationApi.importDefaults()
  ElMessage.success(data.message)
  await load()
}

async function runEvaluation(ids: number[] = []) {
  if (!enabledCases.value.length) {
    ElMessage.warning('请先创建并启用评估用例')
    return
  }
  running.value = true
  try {
    await evaluationApi.run({
      name: runName.value.trim() || undefined,
      case_ids: ids,
    })
    ElMessage.success('评估已完成')
    runName.value = ''
    selectedCases.value = []
    await load()
    activeTab.value = 'runs'
  } finally {
    running.value = false
  }
}

async function openRun(row: EvalRun) {
  const { data } = await evaluationApi.runDetail(row.id)
  runDetail.value = data
  compareRunId.value = null
  comparisonRun.value = null
  detailVisible.value = true
}

async function loadComparison() {
  if (!compareRunId.value) {
    comparisonRun.value = null
    return
  }
  const { data } = await evaluationApi.runDetail(compareRunId.value)
  comparisonRun.value = data
}

function comparisonRows() {
  if (!runDetail.value || !comparisonRun.value) return []
  const other = new Map(comparisonRun.value.results.map((item) => [item.case_id, item]))
  return runDetail.value.results.map((current) => {
    const previous = other.get(current.case_id)
    return {
      question: current.question,
      currentPassed: Boolean(current.passed),
      previousPassed: Boolean(previous?.passed),
      currentLatency: current.latency_ms,
      previousLatency: previous?.latency_ms ?? null,
    }
  })
}

function openResult(result: EvalResult) {
  selectedResult.value = result
  reviewForm.judgement = result.manual_judgement
  reviewForm.note = result.manual_note || ''
  resultDrawer.value = true
}

async function saveReview() {
  if (!selectedResult.value) return
  await evaluationApi.review(selectedResult.value.id, reviewForm)
  ElMessage.success('人工评价已保存')
  if (runDetail.value) {
    await openRun(runDetail.value)
  }
}

onMounted(load)
</script>

<template>
  <div v-loading="loading" class="page-shell">
    <PageHeader
      eyebrow="RAG EVALUATION"
      title="问答评估"
      description="用固定问题检查检索、回答与引用质量，并保留每次运行配置快照。"
    >
      <el-button :icon="Refresh" @click="load">刷新</el-button>
      <el-button v-if="canManageCases" type="primary" :icon="Plus" @click="openCreate">新增用例</el-button>
    </PageHeader>

    <div class="evaluation-note">
      <DataAnalysis />
      <span>
        规则通过仅代表引用和格式符合要求。请结合参考答案与引用原文进行人工评价，评估不会写入普通会话历史。
      </span>
    </div>

    <el-tabs v-model="activeTab" class="evaluation-tabs">
      <el-tab-pane label="评估用例" name="cases">
        <section class="surface">
          <div class="surface-head">
            <div>
              <h2 class="surface-title">固定评估集</h2>
              <p class="surface-subtitle">已启用 {{ enabledCases.length }} / {{ cases.length }} 条</p>
            </div>
            <div class="toolbar run-toolbar">
              <el-input v-model="runName" placeholder="运行名称（可选）" style="width: 220px" />
              <el-button v-if="canRun" :disabled="!selectedCases.length" @click="runEvaluation(selectedCases)">
                运行选中（{{ selectedCases.length }}）
              </el-button>
              <el-button v-if="canRun" type="primary" :icon="VideoPlay" :loading="running" @click="runEvaluation()">
                运行启用用例
              </el-button>
            </div>
          </div>
          <el-table
            :data="cases"
            size="large"
            @selection-change="(rows: EvalCase[]) => (selectedCases = rows.map((row) => row.id))"
          >
            <el-table-column type="selection" width="48" />
            <el-table-column label="用例 / 问题" min-width="320">
              <template #default="{ row }">
                <div class="case-cell">
                  <b>{{ row.name }}</b>
                  <span>{{ row.question }}</span>
                </div>
              </template>
            </el-table-column>
            <el-table-column label="预期检索" width="120">
              <template #default="{ row }">{{ row.retrieval_type }}</template>
            </el-table-column>
            <el-table-column label="来源要求" width="150">
              <template #default="{ row }">
                {{ row.min_chunks }} 个片段 / {{ row.min_documents }} 份资料
              </template>
            </el-table-column>
            <el-table-column label="状态" width="96">
              <template #default="{ row }">
                <StatusBadge :status="row.enabled ? 'completed' : 'cancelled'" :label="row.enabled ? '已启用' : '已停用'" />
              </template>
            </el-table-column>
            <el-table-column label="操作" width="140" fixed="right">
              <template #default="{ row }">
                <el-button v-if="canManageCases" link type="primary" @click="openEdit(row)">编辑</el-button>
                <el-button v-if="canManageCases" link type="danger" @click="removeCase(row)">删除</el-button>
              </template>
            </el-table-column>
          </el-table>
          <div v-if="!cases.length" class="empty-hint">
            <el-button v-if="canManageCases" text type="primary" @click="importDefaults">导入一组采收放行示例用例</el-button>
          </div>
        </section>
      </el-tab-pane>

      <el-tab-pane label="运行记录" name="runs">
        <section class="surface">
          <div class="surface-head">
            <div>
              <h2 class="surface-title">历史运行</h2>
              <p class="surface-subtitle">每次运行保留模型、检索参数与知识库快照</p>
            </div>
            <span class="muted">{{ runs.length }} 次运行</span>
          </div>
          <el-table :data="runs" size="large">
            <el-table-column label="运行" min-width="270">
              <template #default="{ row }">
                <div class="case-cell">
                  <b>#{{ row.id }} · {{ row.name }}</b>
                  <span>{{ row.model || '未记录模型' }} · {{ formatDate(row.started_at, true) }}</span>
                </div>
              </template>
            </el-table-column>
            <el-table-column label="执行状态" width="108">
              <template #default="{ row }"><StatusBadge :status="row.status" /></template>
            </el-table-column>
            <el-table-column label="规则通过" width="120">
              <template #default="{ row }">
                <b class="pass-count">{{ row.passed_count }} / {{ row.total_count }}</b>
              </template>
            </el-table-column>
            <el-table-column label="错误" width="88">
              <template #default="{ row }">{{ row.error_count }}</template>
            </el-table-column>
            <el-table-column label="平均耗时" width="120">
              <template #default="{ row }">{{ formatDuration(row.avg_latency_ms) }}</template>
            </el-table-column>
            <el-table-column label="操作" width="92">
              <template #default="{ row }">
                <el-button link type="primary" @click="openRun(row)">查看</el-button>
              </template>
            </el-table-column>
          </el-table>
          <div v-if="!runs.length" class="empty-hint">尚未运行问答评估。</div>
        </section>
      </el-tab-pane>
    </el-tabs>

    <el-dialog v-model="caseDialog" :title="editingId ? '编辑评估用例' : '新增评估用例'" width="650px">
      <el-form ref="caseFormRef" :model="caseForm" label-position="top">
        <el-form-item label="用例名称" required>
          <el-input v-model="caseForm.name" maxlength="100" placeholder="例如：安全间隔期不足处理" />
        </el-form-item>
        <el-form-item label="评估问题" required>
          <el-input
            v-model="caseForm.question"
            type="textarea"
            :rows="3"
            maxlength="8000"
            show-word-limit
            placeholder="输入需要固定评估的问题"
          />
        </el-form-item>
        <div class="form-grid">
          <el-form-item label="预期检索类型">
            <el-select v-model="caseForm.retrieval_type">
              <el-option label="不限类型" value="unrestricted" />
              <el-option label="主题检索" value="topic" />
              <el-option label="资料概览" value="overview" />
              <el-option label="知识点举例" value="knowledge_point" />
              <el-option label="资料未覆盖" value="unanswerable" />
            </el-select>
          </el-form-item>
          <el-form-item label="启用用例">
            <el-switch v-model="caseForm.enabled" />
          </el-form-item>
          <el-form-item label="最少引用片段">
            <el-input-number v-model="caseForm.min_chunks" :min="0" :max="20" />
          </el-form-item>
          <el-form-item label="最少来源文档">
            <el-input-number v-model="caseForm.min_documents" :min="0" :max="20" />
          </el-form-item>
        </div>
        <el-form-item label="参考答案 / 人工核对要点">
          <el-input v-model="caseForm.reference_answer" type="textarea" :rows="2" />
        </el-form-item>
        <div class="form-grid">
          <el-form-item label="预期资料文件名，每行一个">
            <el-input v-model="caseForm.expected_files_text" type="textarea" :rows="3" />
          </el-form-item>
          <el-form-item label="不应出现的表述，每行一个">
            <el-input v-model="caseForm.forbidden_phrases_text" type="textarea" :rows="3" />
          </el-form-item>
        </div>
      </el-form>
      <template #footer>
        <el-button @click="caseDialog = false">取消</el-button>
        <el-button type="primary" @click="saveCase">保存用例</el-button>
      </template>
    </el-dialog>

    <el-drawer v-model="detailVisible" :with-header="false" size="760px">
      <div v-if="runDetail" class="run-detail">
        <div class="drawer-heading">
          <div>
            <div class="eyebrow">EVALUATION RUN</div>
            <h2>#{{ runDetail.id }} · {{ runDetail.name }}</h2>
            <p>{{ runDetail.model }} · {{ formatDate(runDetail.started_at, true) }}</p>
          </div>
          <el-button @click="detailVisible = false">关闭</el-button>
        </div>
        <div class="run-stats">
          <div><span>规则通过 / 总数</span><b>{{ runDetail.passed_count }} / {{ runDetail.total_count }}</b></div>
          <div><span>执行异常</span><b>{{ runDetail.error_count }}</b></div>
          <div><span>平均耗时</span><b>{{ formatDuration(runDetail.avg_latency_ms) }}</b></div>
        </div>
        <div class="compare-bar">
          <span>对比历史运行</span>
          <el-select v-model="compareRunId" clearable placeholder="选择另一次运行" style="width: 260px" @change="loadComparison">
            <el-option
              v-for="run in runs.filter((item) => item.id !== runDetail.id && item.status === 'completed')"
              :key="run.id"
              :value="run.id"
              :label="`#${run.id} · ${run.name}`"
            />
          </el-select>
        </div>
        <div v-if="comparisonRun" class="comparison-panel">
          <div class="comparison-summary">
            <div><span>规则通过变化</span><b>{{ runDetail.passed_count - comparisonRun.passed_count >= 0 ? '+' : '' }}{{ runDetail.passed_count - comparisonRun.passed_count }}</b></div>
            <div><span>平均耗时变化</span><b>{{ formatDuration((runDetail.avg_latency_ms || 0) - (comparisonRun.avg_latency_ms || 0)) }}</b></div>
            <div>
              <span>新运行 / 对比运行</span>
              <b>{{ runDetail.passed_count }}/{{ runDetail.total_count }} → {{ comparisonRun.passed_count }}/{{ comparisonRun.total_count }}</b>
            </div>
          </div>
          <div class="comparison-list">
            <div v-for="row in comparisonRows()" :key="row.question">
              <span :class="{ passed: row.previousPassed }">{{ row.previousPassed ? '通过' : '未通过' }}</span>
              <p>{{ row.question }}</p>
              <span :class="{ passed: row.currentPassed }">{{ row.currentPassed ? '通过' : '未通过' }}</span>
              <small>{{ formatDuration(row.previousLatency) }} → {{ formatDuration(row.currentLatency) }}</small>
            </div>
          </div>
        </div>
        <div class="result-list">
          <button
            v-for="result in runDetail.results"
            :key="result.id"
            type="button"
            class="result-row"
            @click="openResult(result)"
          >
            <span class="result-row__state" :class="{ passed: result.passed }">
              {{ result.passed ? '通过' : '未通过' }}
            </span>
            <span class="result-row__copy">
              <b>{{ result.question }}</b>
              <small>
                {{ result.checks_json.filter((check) => check.passed).length }} /
                {{ result.checks_json.length }} 条规则 · {{ formatDuration(result.latency_ms) }}
              </small>
            </span>
            <StatusBadge :status="result.manual_judgement" />
          </button>
        </div>
      </div>
    </el-drawer>

    <el-drawer v-model="resultDrawer" :with-header="false" size="720px" append-to-body>
      <div v-if="selectedResult" class="result-detail">
        <div class="drawer-heading">
          <div>
            <div class="eyebrow">RESULT DETAIL</div>
            <h2>评估详情</h2>
            <p>{{ selectedResult.question }}</p>
          </div>
          <el-button @click="resultDrawer = false">关闭</el-button>
        </div>
        <h3>规则检查</h3>
        <div class="check-grid">
          <div v-for="check in selectedResult.checks_json" :key="check.code" :class="{ failed: !check.passed }">
            <i>{{ check.passed ? '✓' : '×' }}</i>
            {{ check.label }}
          </div>
        </div>
        <h3>实际回答</h3>
        <div class="answer-block">{{ selectedResult.answer || '本次运行未生成回答。' }}</div>
        <h3>引用原文</h3>
        <div class="citation-list">
          <article v-for="citation in selectedResult.citations_json" :key="citation.citation_id">
            <b>{{ citation.document_title }} · 片段 {{ citation.chunk_no }}</b>
            <p>{{ citation.content }}</p>
          </article>
          <el-empty v-if="!selectedResult.citations_json.length" description="没有可验证引用" />
        </div>
        <div v-if="canReview" class="review-box">
          <h3>人工评价</h3>
          <el-radio-group v-model="reviewForm.judgement">
            <el-radio-button value="approved">人工认可</el-radio-button>
            <el-radio-button value="needs_improvement">需改进</el-radio-button>
            <el-radio-button value="pending">待评价</el-radio-button>
          </el-radio-group>
          <el-input v-model="reviewForm.note" type="textarea" :rows="3" placeholder="评价备注（选填）" />
          <el-button type="primary" @click="saveReview">保存人工评价</el-button>
        </div>
      </div>
    </el-drawer>
  </div>
</template>

<style scoped>
.evaluation-note {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 13px 15px;
  border: 1px solid #e4e9e6;
  border-radius: 11px;
  color: #68766e;
  background: #f8faf8;
  font-size: 11px;
  line-height: 1.7;
}

.evaluation-note :deep(svg) {
  width: 15px;
  flex: 0 0 auto;
  margin-top: 2px;
  color: var(--brand);
}

.evaluation-tabs {
  --el-tabs-header-height: 42px;
}

.evaluation-tabs :deep(.el-tabs__header) {
  margin-bottom: 14px;
}

.evaluation-tabs :deep(.el-tabs__item) {
  font-size: 13px;
  font-weight: 600;
}

.run-toolbar {
  justify-content: flex-end;
}

.case-cell {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.case-cell b {
  color: #304238;
  font-size: 12px;
}

.case-cell span {
  overflow: hidden;
  max-width: 560px;
  color: #849089;
  font-size: 11px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.pass-count {
  color: var(--brand);
  font-size: 12px;
}

.form-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0 16px;
}

.drawer-heading {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 20px;
}

.drawer-heading h2 {
  margin: 7px 0 4px;
  color: #273a30;
  font-size: 21px;
  letter-spacing: -0.03em;
}

.drawer-heading p {
  max-width: 580px;
  margin: 0;
  color: #849089;
  font-size: 11px;
  line-height: 1.6;
}

.run-detail,
.result-detail {
  padding: 30px;
}

.run-stats {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 10px;
  margin-bottom: 18px;
}

.run-stats div {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 14px;
  border: 1px solid var(--line);
  border-radius: 11px;
}

.run-stats span {
  color: #849089;
  font-size: 10px;
}

.run-stats b {
  color: #2e4137;
  font-size: 19px;
}

.result-list {
  display: grid;
  gap: 8px;
}

.compare-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 14px;
  padding: 12px;
  border-radius: 10px;
  background: #f7f9f7;
}

.compare-bar > span {
  color: #67766d;
  font-size: 10px;
  font-weight: 650;
}

.comparison-panel {
  margin-bottom: 18px;
  padding: 14px;
  border: 1px solid #dfe8e2;
  border-radius: 11px;
  background: #fbfcfb;
}

.comparison-summary {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 9px;
  margin-bottom: 12px;
}

.comparison-summary div {
  display: flex;
  flex-direction: column;
  gap: 5px;
  padding: 10px;
  border-radius: 8px;
  background: #f1f6f3;
}

.comparison-summary span {
  color: #86928b;
  font-size: 9px;
}

.comparison-summary b {
  color: #2e4639;
  font-size: 14px;
}

.comparison-list {
  display: grid;
  gap: 6px;
}

.comparison-list > div {
  display: grid;
  align-items: center;
  grid-template-columns: 58px minmax(0, 1fr) 58px 110px;
  gap: 8px;
  padding: 8px;
  border-top: 1px solid #eef2ef;
}

.comparison-list span {
  padding: 3px 5px;
  border-radius: 5px;
  color: #a44d48;
  background: #fbeceb;
  font-size: 8px;
  text-align: center;
}

.comparison-list span.passed {
  color: #2d735a;
  background: #eaf5ef;
}

.comparison-list p {
  overflow: hidden;
  margin: 0;
  color: #4b5d52;
  font-size: 9px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.comparison-list small {
  color: #8c9791;
  font-size: 8px;
  text-align: right;
}

.result-row {
  display: flex;
  align-items: center;
  gap: 11px;
  padding: 12px;
  border: 1px solid var(--line);
  border-radius: 11px;
  text-align: left;
  background: #fff;
  cursor: pointer;
}

.result-row:hover {
  border-color: #bfd1c7;
}

.result-row__state {
  padding: 4px 7px;
  border-radius: 6px;
  color: #a24c47;
  background: #fbeceb;
  font-size: 9px;
  font-weight: 700;
}

.result-row__state.passed {
  color: #2e745b;
  background: #eaf5ef;
}

.result-row__copy {
  display: flex;
  min-width: 0;
  flex: 1;
  flex-direction: column;
  gap: 3px;
}

.result-row__copy b {
  overflow: hidden;
  color: #3a4c42;
  font-size: 11px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.result-row__copy small {
  color: #939d97;
  font-size: 9px;
}

.result-detail h3 {
  margin: 22px 0 9px;
  color: #34453c;
  font-size: 13px;
}

.check-grid {
  display: grid;
  gap: 7px;
}

.check-grid div {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 10px;
  border-radius: 8px;
  color: #4f6358;
  background: #f3f8f5;
  font-size: 10px;
}

.check-grid div.failed {
  color: #994a46;
  background: #fcf0ef;
}

.check-grid i {
  font-style: normal;
  font-weight: 800;
}

.answer-block {
  padding: 15px;
  border: 1px solid var(--line);
  border-radius: 11px;
  color: #415148;
  background: #fff;
  font-size: 11px;
  line-height: 1.8;
  white-space: pre-wrap;
}

.citation-list {
  display: grid;
  gap: 8px;
}

.citation-list article {
  padding: 12px;
  border: 1px solid var(--line);
  border-radius: 9px;
}

.citation-list b {
  color: var(--brand);
  font-size: 10px;
}

.citation-list p {
  margin: 7px 0 0;
  color: #5d6b63;
  font-size: 10px;
  line-height: 1.7;
  white-space: pre-wrap;
}

.review-box {
  display: grid;
  gap: 12px;
  margin-top: 24px;
  padding: 18px;
  border-radius: 12px;
  background: #f6f9f7;
}

.review-box h3 {
  margin: 0;
}

@media (max-width: 760px) {
  .run-toolbar {
    width: 100%;
  }

  .form-grid {
    grid-template-columns: 1fr;
  }

  .run-stats {
    grid-template-columns: 1fr;
  }
}
</style>

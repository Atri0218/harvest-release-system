<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  Aim,
  ArrowLeft,
  CircleCheck,
  Delete,
  DocumentChecked,
  EditPen,
  Finished,
  Refresh,
  VideoPlay,
  Warning,
} from '@element-plus/icons-vue'
import { lotApi } from '@/api'
import PageHeader from '@/components/PageHeader.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { useAuthStore } from '@/stores/auth'
import type { LotCorrectiveTask, LotWorkbench } from '@/types'
import { formatDate } from '@/utils/format'
import { dispositionHint, dispositionLabel, issueLabel } from '@/utils/quality'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const loading = ref(false)
const actionLoading = ref(false)
const workbench = ref<LotWorkbench | null>(null)
const activeTab = ref('overview')
const submitVisible = ref(false)
const reviewVisible = ref(false)
const taskSaving = ref(false)
const startingTaskId = ref<number | null>(null)
const activeTask = ref<LotCorrectiveTask | null>(null)
const submitForm = reactive({ result: '', note: '', evidence: '' })
const reviewForm = reactive({ decision: 'approve', note: '' })
const releaseVisible = ref(false)
const releaseForm = reactive({
  actual_harvest_date: '',
  quantity: null as number | null,
  quantity_unit: '公斤',
  signature: '',
})
const lot = computed(() => workbench.value?.lot || null)
const cycle = computed(() => workbench.value?.cycle || null)
const summary = computed(() => workbench.value?.summary || null)
const latestCheck = computed(() => workbench.value?.check_history[0] || null)
const issuedCertificate = computed(
  () => workbench.value?.certificates.find((item) => item.status === 'issued') || null,
)

// 出库进度：证面数量决定还能发多少货，全部发完后批次会自动归档为已采收
const shipmentProgress = computed(() => {
  const data = workbench.value?.summary
  if (!data) return null
  const total = data.certificate_quantity != null ? Number(data.certificate_quantity) : null
  const shipped = Number(data.shipped_quantity || 0)
  const remaining = data.remaining_quantity != null ? Number(data.remaining_quantity) : null
  const percent = total ? Math.min(100, Math.round((shipped / total) * 100)) : 0
  return {
    total,
    shipped,
    remaining,
    percent,
    complete: remaining != null && remaining <= 0,
    lotCount: data.shipment_count,
    consigneeCount: data.consignee_count,
  }
})

function goShipments() {
  router.push('/shipments')
}

const canCheck = computed(() => ['admin', 'qc'].includes(auth.user?.role || ''))
const canCreateTestReport = computed(() =>
  ['admin', 'data_steward'].includes(auth.user?.role || ''),
)
const canRelease = computed(() => auth.user?.role === 'qc')
const canCancel = computed(() => ['admin', 'qc'].includes(auth.user?.role || ''))
const canDelete = computed(() => ['admin', 'operator'].includes(auth.user?.role || ''))
const canHandleTask = computed(() =>
  ['admin', 'data_steward'].includes(auth.user?.role || ''),
)
const canReviewTask = computed(() => auth.user?.role === 'qc')

const steps = computed(() => {
  const data = workbench.value
  if (!data) return []
  const checkStatus = data.summary.latest_check_status
  return [
    {
      key: 'batch',
      label: '批次建立',
      detail: `计划 ${formatDate(data.lot.planned_harvest_date)} 采收`,
      state: 'complete',
    },
    {
      key: 'medication',
      label: '用药证据',
      detail: data.summary.spray_count ? `${data.summary.spray_count} 条施药记录` : '尚无用药记录',
      state: data.summary.spray_count ? 'complete' : 'warning',
    },
    {
      key: 'tests',
      label: '残留检测',
      detail: data.summary.test_report_count
        ? `${data.summary.test_report_count} 份报告，待复核 ${data.summary.pending_test_report_count} 份`
        : '尚无检测报告',
      state:
        data.summary.failed_test_count > 0
          ? 'blocked'
          : data.summary.approved_test_report_count > 0
            ? 'complete'
            : 'warning',
    },
    {
      key: 'check',
      label: '自动核查',
      detail: checkStatus ? `结论 ${checkStatus}` : '尚未执行核查',
      state:
        checkStatus === 'allowed'
          ? 'complete'
          : checkStatus
            ? 'blocked'
            : 'warning',
    },
    {
      key: 'release',
      label: '人工放行',
      detail:
        data.lot.status === 'released'
          ? `${data.lot.release_by || 'QC'} 已签字`
          : data.lot.status === 'pending_release'
            ? '等待 QC 签字'
            : data.lot.status === 'suspended'
              ? '原放行已暂停'
              : '尚未放行',
      state:
        data.lot.status === 'released'
          ? 'complete'
          : data.lot.status === 'pending_release'
            ? 'current'
            : data.lot.status === 'suspended'
              ? 'blocked'
              : 'waiting',
    },
    {
      key: 'certificate',
      label: '合格证',
      detail: data.summary.certificate_no || (data.lot.status === 'released' ? '待签发' : '等待放行'),
      state: data.summary.certificate_no
        ? 'complete'
        : data.lot.status === 'released'
          ? 'current'
          : 'waiting',
    },
  ]
})

async function load() {
  const id = Number(route.params.id)
  if (!Number.isFinite(id)) return
  loading.value = true
  try {
    const { data } = await lotApi.workbench(id)
    workbench.value = data
  } finally {
    loading.value = false
  }
}

function goBack() {
  router.push('/lots')
}

async function runCheck() {
  if (!lot.value) return
  actionLoading.value = true
  try {
    await lotApi.check(lot.value.id)
    ElMessage.success('核查完成')
    activeTab.value = 'checks'
    await load()
  } finally {
    actionLoading.value = false
  }
}

function openTestReports() {
  if (!lot.value) return
  router.push({ path: '/test-reports', query: { lot_id: String(lot.value.id) } })
}

function reportConclusion(report: { items: Array<{ passed: boolean }> }) {
  return report.items.every((item) => item.passed) ? '未发现超标' : '存在超标项目'
}

async function startTask(task: LotCorrectiveTask) {
  if (!lot.value) return
  startingTaskId.value = task.id
  try {
    await lotApi.startTask(lot.value.id, task.id, {
      note: '数据员已联系现场人员开始核查',
    })
    ElMessage.success('任务已进入处理中')
    await load()
  } finally {
    startingTaskId.value = null
  }
}

function openSubmitTask(task: LotCorrectiveTask) {
  activeTask.value = task
  submitForm.result = task.handling_result || ''
  submitForm.note = ''
  submitForm.evidence = ''
  submitVisible.value = true
}

async function submitTaskResult() {
  if (!lot.value || !activeTask.value) return
  if (!submitForm.result.trim()) {
    ElMessage.warning('请填写现场处理结果')
    return
  }
  taskSaving.value = true
  try {
    await lotApi.submitTask(lot.value.id, activeTask.value.id, {
      result: submitForm.result.trim(),
      note: submitForm.note.trim() || undefined,
      evidence: submitForm.evidence
        ? { description: submitForm.evidence.trim() }
        : {},
    })
    ElMessage.success('处理结果已提交，等待 QC 复核')
    submitVisible.value = false
    await load()
  } finally {
    taskSaving.value = false
  }
}

function openReviewTask(task: LotCorrectiveTask) {
  activeTask.value = task
  reviewForm.decision = 'approve'
  reviewForm.note = ''
  reviewVisible.value = true
}

async function reviewTask() {
  if (!lot.value || !activeTask.value) return
  if (reviewForm.decision === 'return' && !reviewForm.note.trim()) {
    ElMessage.warning('退回任务必须填写原因')
    return
  }
  taskSaving.value = true
  try {
    await lotApi.reviewTask(lot.value.id, activeTask.value.id, {
      decision: reviewForm.decision,
      note: reviewForm.note.trim() || undefined,
    })
    ElMessage.success(reviewForm.decision === 'approve' ? '处置任务已完成' : '任务已退回')
    reviewVisible.value = false
    await load()
  } finally {
    taskSaving.value = false
  }
}

async function openRelease() {
  if (!lot.value) return
  releaseForm.actual_harvest_date =
    lot.value.actual_harvest_date || new Date().toISOString().slice(0, 10)
  releaseForm.quantity = lot.value.quantity ?? null
  releaseForm.quantity_unit = lot.value.quantity_unit || '公斤'
  releaseForm.signature = ''
  releaseVisible.value = true
}

async function confirmRelease() {
  if (!lot.value) return
  if (!releaseForm.actual_harvest_date) {
    ElMessage.warning('请填写实际采收日')
    return
  }
  if (!releaseForm.signature.trim()) {
    ElMessage.warning('放行必须签字')
    return
  }
  actionLoading.value = true
  try {
    await lotApi.update(lot.value.id, {
      actual_harvest_date: releaseForm.actual_harvest_date,
      quantity: releaseForm.quantity,
      quantity_unit: releaseForm.quantity_unit,
    })
    // 按实际采收日重新核查：日期变了，旧的核查结论不能直接用来放行
    await lotApi.check(lot.value.id)
    await load()
    const gate = lot.value?.latest_check?.gate_status
    if (gate !== 'allowed') {
      releaseVisible.value = false
      ElMessage.warning(
        `按实际采收日 ${releaseForm.actual_harvest_date} 重新核查结论为「${
          gate === 'blocked' ? '已阻断' : '证据不足'
        }」，不能放行，请先处理未闭环问题`,
      )
      return
    }
    await lotApi.decide(lot.value.id, {
      action: 'release',
      signature: releaseForm.signature,
      reason: 'QC 人工放行',
      actual_harvest_date: releaseForm.actual_harvest_date,
    })
    releaseVisible.value = false
    ElMessage.success('批次已人工放行')
    activeTab.value = 'release'
    await load()
  } finally {
    actionLoading.value = false
  }
}

function openCertificate() {
  if (!lot.value || !issuedCertificate.value) return
  router.push(`/lots/${lot.value.id}/certificate`)
}

async function issueCertificate() {
  if (!lot.value) return
  const { data } = await lotApi.evaluateCertificate(lot.value.id)
  if (!data.eligible) {
    ElMessage.warning(data.reasons.join('；'))
    return
  }
  await ElMessageBox.confirm(
    '检测、最终核查与人工放行均已满足要求。确认签发本批次合格证？',
    '开证前核对',
    {
      confirmButtonText: '确认签发',
      cancelButtonText: '取消',
      type: 'warning',
    },
  )
  actionLoading.value = true
  try {
    const result = await lotApi.issueCertificate(lot.value.id)
    ElMessage.success(`合格证已签发：${result.data.cert_no}`)
    activeTab.value = 'release'
    await load()
  } finally {
    actionLoading.value = false
  }
}

async function cancelLot() {
  if (!lot.value) return
  await ElMessageBox.confirm(`确认取消批次 ${lot.value.lot_no}？`, '取消批次', {
    type: 'warning',
    confirmButtonText: '确认取消',
    cancelButtonText: '返回',
  })
  await lotApi.decide(lot.value.id, { action: 'cancel', reason: '人工取消批次' })
  ElMessage.success('批次已取消')
  await load()
}

async function deleteLot() {
  if (!lot.value) return
  await ElMessageBox.confirm(`删除草稿批次 ${lot.value.lot_no}？`, '删除批次', {
    type: 'warning',
    confirmButtonText: '删除',
    cancelButtonText: '取消',
  })
  await lotApi.remove(lot.value.id)
  ElMessage.success('草稿批次已删除')
  router.replace('/lots')
}

function openMedication() {
  if (!cycle.value) return
  router.push({ path: '/medication', query: { cycle: String(cycle.value.id) } })
}

function registrationFor(regNo: string | null) {
  if (!regNo) return null
  return workbench.value?.registrations.find((item) => item.registration_no === regNo) || null
}

function severityLabel(severity: string) {
  return severity === 'blocked'
    ? '阻断'
    : severity === 'undecidable'
      ? '证据不足'
      : '需复核'
}

function taskLabel(task: LotCorrectiveTask) {
  if (task.status === 'closed') return '已处理'
  if (task.status === 'submitted') return '待复核'
  if (task.status === 'in_progress') return '处理中'
  return task.due_date && task.due_date < new Date().toISOString().slice(0, 10)
    ? '待处理 · 逾期'
    : '待处理'
}

function taskStatusTone(task: LotCorrectiveTask) {
  if (task.status === 'closed') return 'completed'
  if (task.status === 'submitted') return 'needs_review'
  if (task.status === 'in_progress') return 'processing'
  return 'waiting'
}

function taskRoleLabel(role?: string | null) {
  const labels: Record<string, string> = {
    operator: '生产统计员',
    data_steward: '数据与检测员',
    qc: '质量放行员',
    admin: '系统管理员',
  }
  return role ? labels[role] || role : '待分派'
}

watch(() => route.params.id, load)
onMounted(load)
</script>

<template>
  <div v-loading="loading" class="page-shell">
    <PageHeader
      eyebrow="批次全流程"
      :title="lot?.lot_no || '批次详情'"
      :description="
        cycle
          ? `${cycle.base_name || '未关联基地'} · ${cycle.plot_code || '未关联地块'} · ${cycle.crop_name} · ${cycle.season}`
          : '正在读取批次信息'
      "
    >
      <el-button :icon="ArrowLeft" @click="goBack">返回批次</el-button>
      <el-button :icon="Refresh" :loading="loading" @click="load">刷新</el-button>
      <el-button
        v-if="canCheck && lot && ['planned', 'pending_release'].includes(lot.status)"
        type="primary"
        :icon="DocumentChecked"
        :loading="actionLoading"
        @click="runCheck"
      >
        运行核查
      </el-button>
      <el-button
        v-if="lot && ['planned', 'pending_release', 'released'].includes(lot.status)"
        :icon="Aim"
        @click="openTestReports"
      >
        检测报告
      </el-button>
      <el-button
        v-if="canRelease && lot?.status === 'pending_release'"
        type="success"
        :icon="CircleCheck"
        :loading="actionLoading"
        @click="releaseLot"
      >
        签字放行
      </el-button>
      <el-button
        v-if="canRelease && lot?.status === 'released' && !issuedCertificate"
        type="success"
        :icon="Finished"
        :loading="actionLoading"
        @click="issueCertificate"
      >
        签发合格证
      </el-button>
    </PageHeader>

    <template v-if="workbench && lot && cycle && summary">
      <section class="batch-hero surface">
        <div class="batch-identity">
          <div class="identity-status">
            <span>批次状态</span>
            <StatusBadge :status="lot.status" />
          </div>
          <div class="identity-grid">
            <div>
              <small>计划采收</small>
              <b>{{ formatDate(lot.planned_harvest_date) }}</b>
            </div>
            <div>
              <small>作物品种</small>
              <b>{{ cycle.variety || cycle.crop_name }}</b>
            </div>
            <div>
              <small>创建人</small>
              <b>{{ lot.created_by || '—' }}</b>
            </div>
            <div>
              <small>合格证</small>
              <b>{{ summary.certificate_no || '尚未签发' }}</b>
            </div>
          </div>
        </div>
        <div class="next-step">
          <span>当前下一步</span>
          <b>{{ summary.next_action }}</b>
          <p>系统只给出核查结论，最终放行必须由 QC 核对证据并签字。</p>
        </div>
      </section>

      <section class="workflow-strip">
        <article
          v-for="(step, index) in steps"
          :key="step.key"
          class="workflow-step"
          :class="`is-${step.state}`"
        >
          <span>{{ String(index + 1).padStart(2, '0') }}</span>
          <div>
            <b>{{ step.label }}</b>
            <small>{{ step.detail }}</small>
          </div>
        </article>
      </section>

      <section class="surface workflow-tabs">
        <el-tabs v-model="activeTab">
          <el-tab-pane label="批次总览" name="overview">
            <div class="overview-grid">
              <article class="overview-card conclusion-card">
                <div class="card-heading">
                  <div>
                    <small>当前核查结论</small>
                    <h3>{{ latestCheck ? '最新一次自动核查' : '尚未执行核查' }}</h3>
                  </div>
                  <StatusBadge
                    v-if="latestCheck"
                    :status="latestCheck.gate_status"
                  />
                </div>
                <template v-if="latestCheck">
                  <p class="conclusion-copy">
                    {{
                      latestCheck.gate_status === 'allowed'
                        ? '当前证据满足放行核查条件，进入人工复核与签字环节。'
                        : '当前仍存在需要处理或补充的事实，不能直接放行。'
                    }}
                  </p>
                  <div class="evidence-facts">
                    <div>
                      <span>最早可采收日</span>
                      <b>{{ latestCheck.evidence_json.earliest_allowed_date || '证据不足' }}</b>
                    </div>
                    <div>
                      <span>核查问题</span>
                      <b>{{ latestCheck.issues_json.length }} 项</b>
                    </div>
                    <div>
                      <span>核查时间</span>
                      <b>{{ formatDate(latestCheck.created_at, true) }}</b>
                    </div>
                  </div>
                </template>
                <el-empty v-else description="还没有核查记录">
                  <el-button
                    v-if="canCheck"
                    type="primary"
                    :icon="DocumentChecked"
                    @click="runCheck"
                  >
                    立即核查
                  </el-button>
                </el-empty>
              </article>

              <article class="overview-card">
                <div class="card-heading">
                  <div>
                    <small>证据完整性</small>
                    <h3>一个批次的关键事实</h3>
                  </div>
                </div>
                <div class="fact-list">
                  <div>
                    <span>用药记录</span>
                    <b>{{ summary.spray_count }} 条</b>
                  </div>
                  <div>
                    <span>残留检测</span>
                    <b>
                      {{ summary.test_count }} 条
                      <em v-if="summary.failed_test_count">
                        / 异常 {{ summary.failed_test_count }} 条
                      </em>
                    </b>
                  </div>
                  <div>
                    <span>未闭环处置</span>
                    <b>{{ summary.open_task_count }} 项</b>
                  </div>
                  <div>
                    <span>人工放行</span>
                    <b>{{ lot.release_by || '尚未签字' }}</b>
                  </div>
                </div>
              </article>
            </div>

            <div v-if="latestCheck?.issues_json.length" class="tab-section">
              <div class="section-heading">
                <div>
                  <h3>核查发现</h3>
                  <p>每个问题都有明确的严重程度和处理依据。</p>
                </div>
                <el-button text type="primary" @click="activeTab = 'checks'">查看核查详情</el-button>
              </div>
              <div class="issue-grid">
                <article
                  v-for="(issue, index) in latestCheck.issues_json"
                  :key="`${issue.code}-${index}`"
                  class="issue-card"
                  :class="`severity-${issue.severity}`"
                >
                  <span><Warning /></span>
                  <div>
                    <div>
                      <b>{{ issue.message }}</b>
                      <StatusBadge
                        :status="issue.severity === 'blocked' ? 'blocked' : 'needs_review'"
                        :label="severityLabel(issue.severity)"
                      />
                    </div>
                    <code>{{ issue.code }}</code>
                  </div>
                </article>
              </div>
            </div>
          </el-tab-pane>

          <el-tab-pane :label="`用药与登记证 ${summary.spray_count}`" name="medication">
            <div class="section-heading">
              <div>
                <h3>施药证据</h3>
                <p>这里显示该茬口的全部实际用药记录，核查会读取这些明细。</p>
              </div>
              <el-button text type="primary" @click="openMedication">维护用药记录</el-button>
            </div>
            <el-table :data="workbench.sprays" size="large">
              <el-table-column label="施药日期" width="120">
                <template #default="{ row }">{{ formatDate(row.spray_date) }}</template>
              </el-table-column>
              <el-table-column label="现场原始记录" min-width="260" prop="raw_text" />
              <el-table-column label="药剂明细" min-width="280">
                <template #default="{ row }">
                  <div class="medication-items">
                    <span v-for="item in row.items" :key="item.id">
                      <b>{{ registrationFor(item.reg_no_confirmed)?.pesticide_name || '待确认药剂' }}</b>
                      <small>
                        {{ item.reg_no_confirmed || '无登记证号' }} ·
                        {{ item.dose ?? '?' }} {{ item.dose_unit || '' }}
                      </small>
                    </span>
                    <span v-if="!row.items.length" class="muted">尚无结构化明细</span>
                  </div>
                </template>
              </el-table-column>
              <el-table-column label="操作人" width="110" prop="operator" />
              <el-table-column label="状态" width="100">
                <template #default="{ row }">
                  <StatusBadge
                    :status="row.status === 'confirmed' ? 'completed' : 'needs_review'"
                    :label="row.status === 'confirmed' ? '已确认' : '待补全'"
                  />
                </template>
              </el-table-column>
            </el-table>
            <div v-if="!workbench.sprays.length" class="empty-hint">
              当前茬口尚无用药记录。核查时会按“缺少用药证据”处理。
            </div>
          </el-tab-pane>

          <el-tab-pane :label="`检测报告 ${summary.test_report_count}`" name="tests">
            <div class="section-heading">
              <div>
                <h3>农药残留检测报告</h3>
                <p>报告经 QC 确认为有效证据后，才能作为批次放行依据。</p>
              </div>
              <el-button
                v-if="canCreateTestReport && ['planned', 'pending_release', 'released'].includes(lot.status)"
                type="primary"
                :icon="Aim"
                @click="openTestReports"
              >
                新增检测报告
              </el-button>
            </div>
            <div class="test-summary">
              <span>报告总数 <b>{{ summary.test_report_count }}</b></span>
              <span>待 QC 复核 <b>{{ summary.pending_test_report_count }}</b></span>
              <span>复核有效 <b>{{ summary.approved_test_report_count }}</b></span>
              <span>异常项目 <b :class="{ danger: summary.failed_test_count }">{{ summary.failed_test_count }}</b></span>
            </div>
            <el-table :data="workbench.test_reports" size="large">
              <el-table-column label="报告 / 实验室" min-width="220">
                <template #default="{ row }">
                  <div class="report-main">
                    <b>{{ row.report_no }}</b>
                    <span>{{ row.lab_name || (row.source_type === 'rapid' ? '现场快检' : '未填写实验室') }}</span>
                  </div>
                </template>
              </el-table-column>
              <el-table-column label="样品信息" min-width="220">
                <template #default="{ row }">
                  <div class="report-main">
                    <b>{{ row.sample_no }}</b>
                    <span>{{ row.sample_location || '未填写抽样地点' }}</span>
                  </div>
                </template>
              </el-table-column>
              <el-table-column label="检测日期" width="150">
                <template #default="{ row }">
                  <div class="report-main">
                    <b>{{ formatDate(row.reported_at || row.sampled_at) }}</b>
                    <span v-if="row.sampled_at">抽样 {{ formatDate(row.sampled_at) }}</span>
                  </div>
                </template>
              </el-table-column>
              <el-table-column label="检测项目" min-width="300">
                <template #default="{ row }">
                  <div class="report-items">
                    <span
                      v-for="item in row.items"
                      :key="item.id"
                      :class="{ failed: !item.passed }"
                    >
                      {{ item.item }}：
                      {{ item.below_detection ? '未检出' : `${item.result ?? '—'} ${item.unit || ''}` }}
                      / {{ item.limit_value }} {{ item.unit }}
                    </span>
                  </div>
                </template>
              </el-table-column>
              <el-table-column label="检测结论" width="120">
                <template #default="{ row }">
                  <StatusBadge
                    :status="row.items.every((item: { passed: boolean }) => item.passed) ? 'allowed' : 'blocked'"
                    :label="reportConclusion(row)"
                  />
                </template>
              </el-table-column>
              <el-table-column label="QC 复核" width="130">
                <template #default="{ row }">
                  <StatusBadge
                    :status="row.status === 'approved' ? 'completed' : row.status === 'rejected' ? 'blocked' : 'needs_review'"
                    :label="row.status === 'approved' ? '复核有效' : row.status === 'rejected' ? '已退回' : '待复核'"
                  />
                </template>
              </el-table-column>
            </el-table>
            <div v-if="!workbench.test_reports.length" class="empty-hint">
              尚未录入检测报告，核查结论会是“证据不足”。
            </div>
          </el-tab-pane>

          <el-tab-pane :label="`核查记录 ${workbench.check_history.length}`" name="checks">
            <div class="section-heading">
              <div>
                <h3>不可变核查记录</h3>
                <p>相同证据复用已有核查；证据变化后会形成新的核查记录。</p>
              </div>
              <el-button
                v-if="canCheck && ['planned', 'pending_release'].includes(lot.status)"
                type="primary"
                :icon="DocumentChecked"
                @click="runCheck"
              >
                重新核查
              </el-button>
            </div>
            <div v-for="check in workbench.check_history" :key="check.id" class="check-record">
              <header>
                <div>
                  <b>核查 #{{ check.id }}</b>
                  <span>{{ formatDate(check.created_at, true) }}</span>
                </div>
                <StatusBadge :status="check.gate_status" />
              </header>
              <div class="check-evidence">
                <span>最早可采收：<b>{{ check.evidence_json.earliest_allowed_date || '证据不足' }}</b></span>
                <span>规则版本：<b>{{ check.rule_version }}</b></span>
                <span>问题数量：<b>{{ check.issues_json.length }}</b></span>
              </div>
              <div v-if="check.issues_json.length" class="compact-issues">
                <div v-for="(issue, index) in check.issues_json" :key="`${check.id}-${issue.code}-${index}`">
                  <span>{{ issue.code }}</span>
                  <b>{{ issue.message }}</b>
                </div>
              </div>
              <el-collapse class="technical-details">
                <el-collapse-item title="查看技术信息">
                  <div class="technical-grid">
                    <span>输入哈希</span>
                    <code>{{ check.input_hash }}</code>
                    <span>引擎版本</span>
                    <code>{{ check.engine_version }}</code>
                  </div>
                  <pre>{{ JSON.stringify(check.evidence_json, null, 2) }}</pre>
                </el-collapse-item>
              </el-collapse>
            </div>
            <div v-if="!workbench.check_history.length" class="empty-hint">
              尚未执行核查。
            </div>
          </el-tab-pane>

          <el-tab-pane :label="`处置任务 ${summary.open_task_count}`" name="tasks">
            <div class="section-heading">
              <div>
                <h3>问题处置与复核</h3>
                <p>现场处理结果由数据员代录，QC 复核通过后才关闭任务，未关闭前不能放行。</p>
              </div>
            </div>
            <el-table :data="workbench.corrective_tasks" size="large">
              <el-table-column label="问题 / 处理记录" min-width="340">
                <template #default="{ row }">
                  <div class="task-copy">
                    <b>{{ issueLabel(row.issue_code) }}</b>
                    <span>{{ row.description }}</span>
                    <small>
                      现场处理：{{ row.assignee_name || '待分派' }} ·
                      {{ taskRoleLabel(row.assignee_role) }}
                    </small>
                    <small v-if="row.submitted_by">数据代录：{{ row.submitted_by }}</small>
                    <small v-if="row.handling_result">处理结果：{{ row.handling_result }}</small>
                    <small v-if="row.reviewed_by">
                      QC {{ row.reviewed_by }}：{{ row.review_note || '复核通过' }}
                    </small>
                  </div>
                </template>
              </el-table-column>
              <el-table-column label="处置方式" width="160">
                <template #default="{ row }">
                  <el-tooltip :content="dispositionHint(row.disposition_type)" placement="top">
                    <span class="disp-tag">{{ dispositionLabel(row.disposition_type) }}</span>
                  </el-tooltip>
                </template>
              </el-table-column>
              <el-table-column label="期限" width="120">
                <template #default="{ row }">{{ row.due_date ? formatDate(row.due_date) : '未设置' }}</template>
              </el-table-column>
              <el-table-column label="状态" width="110">
                <template #default="{ row }">
                  <StatusBadge :status="taskStatusTone(row)" :label="taskLabel(row)" />
                </template>
              </el-table-column>
              <el-table-column label="操作" width="168">
                <template #default="{ row }">
                  <el-button
                    v-if="canHandleTask && row.status === 'open'"
                    link
                    type="primary"
                    :icon="VideoPlay"
                    :loading="startingTaskId === row.id"
                    @click="startTask(row)"
                  >
                    开始
                  </el-button>
                  <el-button
                    v-if="canHandleTask && ['open', 'in_progress'].includes(row.status)"
                    link
                    type="primary"
                    :icon="EditPen"
                    @click="openSubmitTask(row)"
                  >
                    录入结果
                  </el-button>
                  <el-button
                    v-if="canReviewTask && row.status === 'submitted'"
                    link
                    type="primary"
                    :icon="CircleCheck"
                    @click="openReviewTask(row)"
                  >
                    复核
                  </el-button>
                  <span v-else-if="row.closed_by" class="muted">{{ row.closed_by }}</span>
                </template>
              </el-table-column>
            </el-table>
            <div v-if="!workbench.corrective_tasks.length" class="empty-hint">
              当前没有处置任务。
            </div>
          </el-tab-pane>

          <el-tab-pane label="放行与合格证" name="release">
            <div class="release-grid">
              <article class="release-card">
                <div class="card-heading">
                  <div>
                    <small>质量责任</small>
                    <h3>人工放行</h3>
                  </div>
                  <StatusBadge :status="lot.status" />
                </div>
                <dl>
                  <div><dt>放行人员</dt><dd>{{ lot.release_by || '尚未签字' }}</dd></div>
                  <div><dt>放行时间</dt><dd>{{ lot.released_at ? formatDate(lot.released_at, true) : '—' }}</dd></div>
                  <div><dt>当前限制</dt><dd>{{ summary.next_action }}</dd></div>
                </dl>
                <el-button
                  v-if="canRelease && lot.status === 'pending_release'"
                  type="success"
                  :icon="CircleCheck"
                  :loading="actionLoading"
                  @click="openRelease"
                >
                  核对并签字放行
                </el-button>
              </article>

              <article class="release-card">
                <div class="card-heading">
                  <div>
                    <small>最终凭证</small>
                    <h3>批次合格证</h3>
                  </div>
                  <StatusBadge
                    :status="issuedCertificate ? 'completed' : 'pending'"
                    :label="issuedCertificate ? '已签发' : '尚未签发'"
                  />
                </div>
                <dl>
                  <div><dt>合格证号</dt><dd>{{ issuedCertificate?.cert_no || '—' }}</dd></div>
                  <div>
                    <dt>采收数量</dt>
                    <dd>
                      {{ lot.quantity ? `${lot.quantity} ${lot.quantity_unit}` : '尚未登记' }}
                    </dd>
                  </div>
                  <div><dt>签发人员</dt><dd>{{ issuedCertificate?.issuer || '—' }}</dd></div>
                  <div>
                    <dt>签发时间</dt>
                    <dd>{{ issuedCertificate?.issued_at ? formatDate(issuedCertificate.issued_at, true) : '—' }}</dd>
                  </div>
                </dl>
                <el-button
                  v-if="canRelease && lot.status === 'released' && !issuedCertificate"
                  type="success"
                  :icon="Finished"
                  :loading="actionLoading"
                  @click="issueCertificate"
                >
                  核对并签发合格证
                </el-button>
                <el-button v-if="issuedCertificate" type="primary" plain @click="openCertificate">
                  查看并打印合格证
                </el-button>
              </article>
            </div>

            <article v-if="issuedCertificate && shipmentProgress" class="release-card shipment-card">
              <div class="card-heading">
                <div>
                  <small>证货去向</small>
                  <h3>出库进度</h3>
                </div>
                <StatusBadge
                  :status="shipmentProgress.complete ? 'completed' : 'pending'"
                  :label="shipmentProgress.complete ? '已全部出库' : '待出库'"
                />
              </div>
              <div class="quota-row">
                <div class="quota-track">
                  <i :style="{ width: `${shipmentProgress.percent}%` }" />
                </div>
                <span class="tabular">
                  {{ shipmentProgress.shipped }} / {{ shipmentProgress.total ?? '—' }} {{ lot.quantity_unit }}
                </span>
              </div>
              <dl>
                <div>
                  <dt>已出库单</dt>
                  <dd>{{ shipmentProgress.lotCount }} 张 · {{ shipmentProgress.consigneeCount }} 个收货方</dd>
                </div>
                <div>
                  <dt>剩余可出</dt>
                  <dd>
                    {{
                      shipmentProgress.remaining == null
                        ? '证书未载明数量'
                        : `${shipmentProgress.remaining} ${lot.quantity_unit}`
                    }}
                  </dd>
                </div>
                <div>
                  <dt>去向登记</dt>
                  <dd>出库单挂在合格证下，可随时回查证面与检测证据</dd>
                </div>
              </dl>
              <el-button type="primary" plain @click="goShipments">去登记出库去向</el-button>
            </article>

            <div
              v-if="
                (canCancel && ['planned', 'pending_release'].includes(lot.status)) ||
                (canDelete && lot.status === 'planned')
              "
              class="danger-zone"
            >
              <div>
                <b>批次终止操作</b>
                <p>取消后不能再继续放行；删除只允许用于尚未形成下游记录的计划草稿。</p>
              </div>
              <div>
                <el-button
                  v-if="canCancel && ['planned', 'pending_release'].includes(lot.status)"
                  @click="cancelLot"
                >
                  取消批次
                </el-button>
                <el-button
                  v-if="canDelete && lot.status === 'planned'"
                  type="danger"
                  plain
                  :icon="Delete"
                  @click="deleteLot"
                >
                  删除草稿
                </el-button>
              </div>
            </div>
          </el-tab-pane>

          <el-tab-pane :label="`流程记录 ${workbench.status_logs.length}`" name="history">
            <div class="section-heading">
              <div>
                <h3>批次状态轨迹</h3>
                <p>记录每次状态变化、操作人和业务原因。</p>
              </div>
            </div>
            <el-timeline>
              <el-timeline-item
                v-for="log in workbench.status_logs"
                :key="log.id"
                :timestamp="formatDate(log.created_at, true)"
              >
                <div class="history-item">
                  <StatusBadge :status="log.to_status" />
                  <b>{{ log.reason || '批次状态更新' }}</b>
                  <span>操作人：{{ log.operator || '系统' }}</span>
                </div>
              </el-timeline-item>
            </el-timeline>
            <div v-if="!workbench.status_logs.length" class="empty-hint">
              暂无状态变更记录。
            </div>
          </el-tab-pane>
        </el-tabs>
      </section>
    </template>

    <el-dialog v-model="submitVisible" title="录入现场处理结果" width="560px">
      <div v-if="activeTask" class="task-context">
        <b>{{ issueLabel(activeTask.issue_code) }} · {{ activeTask.assignee_name || '待分派' }}</b>
        <p>{{ activeTask.description }}</p>
      </div>
      <el-form label-position="top">
        <el-form-item label="现场结果" required>
          <el-input
            v-model="submitForm.result"
            type="textarea"
            :rows="4"
            placeholder="填写现场查看了什么、实际处理了什么、结果如何"
          />
        </el-form-item>
        <el-form-item label="证据说明">
          <el-input
            v-model="submitForm.evidence"
            type="textarea"
            :rows="2"
            placeholder="照片、报告号、日期、现场签字等"
          />
        </el-form-item>
        <el-form-item label="代录备注">
          <el-input
            v-model="submitForm.note"
            type="textarea"
            :rows="2"
            placeholder="例如：电话确认后由数据员代录"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="submitVisible = false">取消</el-button>
        <el-button type="primary" :loading="taskSaving" @click="submitTaskResult">
          提交 QC 复核
        </el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="reviewVisible" title="QC 复核处置结果" width="560px">
      <div v-if="activeTask" class="task-context">
        <b>{{ issueLabel(activeTask.issue_code) }}</b>
        <p>{{ activeTask.handling_result || '未填写处理结果' }}</p>
        <small>
          现场处理人：{{ activeTask.assignee_name || '未指定' }} ·
          代录提交：{{ activeTask.submitted_by || '未知' }}
        </small>
      </div>
      <el-form label-position="top">
        <el-form-item label="复核结论" required>
          <el-radio-group v-model="reviewForm.decision">
            <el-radio-button value="approve">复核通过</el-radio-button>
            <el-radio-button value="return">退回重办</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item :label="reviewForm.decision === 'return' ? '退回原因' : '复核意见'">
          <el-input
            v-model="reviewForm.note"
            type="textarea"
            :rows="3"
            :placeholder="
              reviewForm.decision === 'return'
                ? '必须说明证据或处理结果哪里不合格'
                : '可填写复核意见'
            "
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="reviewVisible = false">取消</el-button>
        <el-button type="primary" :loading="taskSaving" @click="reviewTask">确认复核</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="releaseVisible" title="人工放行" width="480px">
      <div class="release-tip">
        放行会按<b>实际采收日</b>重新核查安全间隔期。若实际采收早于最早可采日，
        核查结论将变为阻断，无法放行。
      </div>
      <el-form label-position="top">
        <el-form-item label="实际采收日" required>
          <el-date-picker
            v-model="releaseForm.actual_harvest_date"
            type="date"
            value-format="YYYY-MM-DD"
            placeholder="选择实际采收日期"
            style="width: 100%"
          />
        </el-form-item>
        <el-form-item label="采收数量">
          <div class="qty-row">
            <el-input-number
              v-model="releaseForm.quantity"
              :min="0"
              :precision="2"
              :controls="false"
              placeholder="采收数量"
            />
            <el-select v-model="releaseForm.quantity_unit" style="width: 96px">
              <el-option label="公斤" value="公斤" />
              <el-option label="吨" value="吨" />
              <el-option label="件" value="件" />
            </el-select>
          </div>
          <div class="form-hint">合格证必须载明数量，留空将无法签发证书</div>
        </el-form-item>
        <el-form-item label="放行签字" required>
          <el-input v-model="releaseForm.signature" placeholder="请输入签字人姓名" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="releaseVisible = false">取消</el-button>
        <el-button type="success" :loading="actionLoading" @click="confirmRelease">
          确认放行
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.batch-hero {
  display: grid;
  grid-template-columns: minmax(0, 1.6fr) minmax(300px, 0.8fr);
  gap: 20px;
  padding: 22px;
}

.batch-identity {
  min-width: 0;
}

.identity-status {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 18px;
}

.identity-status > span {
  color: #88938d;
  font-size: 12px;
}

.identity-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
}

.identity-grid div,
.evidence-facts div {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 13px;
  border-radius: 11px;
  background: #f7f9f7;
}

.identity-grid small,
.evidence-facts span {
  color: #89948e;
  font-size: 11px;
}

.identity-grid b,
.evidence-facts b {
  color: #30443a;
  font-size: 13px;
}

.next-step {
  display: flex;
  flex-direction: column;
  justify-content: center;
  padding: 19px;
  border: 1px solid #dbe8e1;
  border-radius: 13px;
  background: #f2f8f5;
}

.next-step span {
  color: #6f8278;
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.08em;
}

.next-step b {
  margin: 7px 0 8px;
  color: var(--brand-deep);
  font-size: 18px;
}

.next-step p {
  margin: 0;
  color: #77857d;
  font-size: 12px;
  line-height: 1.7;
}

.workflow-strip {
  display: grid;
  grid-template-columns: repeat(6, minmax(0, 1fr));
  overflow: hidden;
  border: 1px solid var(--line);
  border-radius: 14px;
  background: #fff;
}

.workflow-step {
  position: relative;
  display: flex;
  align-items: center;
  gap: 9px;
  min-width: 0;
  padding: 15px 13px;
  border-right: 1px solid #edf1ee;
}

.workflow-step:last-child {
  border-right: 0;
}

.workflow-step > span {
  display: grid;
  width: 27px;
  height: 27px;
  flex: 0 0 auto;
  place-items: center;
  border-radius: 9px;
  color: #8b9690;
  background: #f1f4f2;
  font-size: 9px;
  font-weight: 750;
}

.workflow-step div {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 3px;
}

.workflow-step b {
  color: #3b4b42;
  font-size: 12px;
}

.workflow-step small {
  overflow: hidden;
  color: #8d9791;
  font-size: 10px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.workflow-step.is-complete > span {
  color: #26705a;
  background: #e7f4ed;
}

.workflow-step.is-current {
  background: #fffaf2;
}

.workflow-step.is-current > span,
.workflow-step.is-warning > span {
  color: #97692f;
  background: #fbefdf;
}

.workflow-step.is-blocked > span {
  color: #a64d49;
  background: #fbeceb;
}

.workflow-tabs {
  overflow: hidden;
  padding: 0 22px 22px;
}

.workflow-tabs :deep(.el-tabs__header) {
  margin-bottom: 20px;
}

.overview-grid,
.release-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
}

.overview-card,
.release-card {
  padding: 18px;
  border: 1px solid var(--line);
  border-radius: 13px;
}

.card-heading {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}

.card-heading small {
  color: var(--brand);
  font-size: 10px;
  font-weight: 750;
  letter-spacing: 0.08em;
}

.card-heading h3,
.section-heading h3 {
  margin: 6px 0 0;
  color: #263a30;
  font-size: 15px;
}

.conclusion-copy {
  margin: 14px 0;
  color: #65736b;
  font-size: 12px;
  line-height: 1.75;
}

.evidence-facts {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 9px;
}

.fact-list {
  display: grid;
  gap: 9px;
  margin-top: 15px;
}

.fact-list div {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 11px 12px;
  border-radius: 9px;
  background: #f7f9f7;
}

.fact-list span {
  color: #7c8981;
  font-size: 12px;
}

.fact-list b {
  color: #34483d;
  font-size: 12px;
}

.fact-list em {
  color: #aa4d48;
  font-style: normal;
}

.tab-section {
  margin-top: 22px;
  padding-top: 20px;
  border-top: 1px solid var(--line);
}

.section-heading {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 15px;
}

.section-heading p {
  margin: 5px 0 0;
  color: #7e8a83;
  font-size: 12px;
}

.issue-grid {
  display: grid;
  gap: 9px;
}

.issue-card {
  display: flex;
  gap: 11px;
  padding: 13px;
  border: 1px solid #ecd9d6;
  border-radius: 11px;
  background: #fffafa;
}

.issue-card > span {
  display: grid;
  width: 29px;
  height: 29px;
  flex: 0 0 auto;
  place-items: center;
  border-radius: 8px;
  color: #a24e49;
  background: #fbe9e7;
}

.issue-card svg {
  width: 14px;
}

.issue-card > div {
  min-width: 0;
  flex: 1;
}

.issue-card > div > div {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.issue-card b {
  color: #4e423e;
  font-size: 12px;
}

.issue-card code {
  display: inline-block;
  margin-top: 6px;
  color: #9b817b;
  font-size: 10px;
}

.medication-items {
  display: grid;
  gap: 6px;
}

.medication-items span {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.medication-items b {
  color: #3d5548;
  font-size: 12px;
}

.medication-items small {
  color: #8a958f;
  font-size: 10px;
}

.check-record {
  margin-bottom: 15px;
  padding: 16px;
  border: 1px solid var(--line);
  border-radius: 13px;
}

.check-record > header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}

.check-record > header div {
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.check-record > header b {
  color: #30453a;
  font-size: 13px;
}

.check-record > header span {
  color: #8c9791;
  font-size: 11px;
}

.check-evidence {
  display: flex;
  flex-wrap: wrap;
  gap: 9px;
  margin: 13px 0;
}

.check-evidence span {
  padding: 5px 8px;
  border-radius: 7px;
  color: #78867e;
  background: #f4f7f5;
  font-size: 10px;
}

.check-evidence b {
  color: #405247;
}

.compact-issues {
  display: grid;
  gap: 7px;
}

.compact-issues div {
  display: grid;
  grid-template-columns: 180px minmax(0, 1fr);
  gap: 10px;
  padding: 9px 10px;
  border-radius: 8px;
  background: #faf8f7;
}

.compact-issues span {
  color: #9a625c;
  font: 10px "Cascadia Code", Consolas, monospace;
}

.compact-issues b {
  color: #655650;
  font-size: 11px;
}

.technical-details {
  margin-top: 11px;
}

.technical-grid {
  display: grid;
  grid-template-columns: 90px minmax(0, 1fr);
  gap: 7px 12px;
  color: #77847c;
  font-size: 10px;
}

.technical-grid code {
  overflow-wrap: anywhere;
}

.technical-details pre {
  max-height: 220px;
  padding: 10px;
  overflow: auto;
  border-radius: 8px;
  color: #5f6e66;
  background: #f5f7f5;
  font: 10px/1.6 "Cascadia Code", Consolas, monospace;
}

.disp-tag {
  display: inline-block;
  padding: 3px 8px;
  border-radius: 5px;
  color: #4b6353;
  background: #eef4ef;
  font-size: 10px;
  cursor: help;
}

.task-copy {
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.task-copy b {
  color: #3c5145;
  font-size: 12px;
}

.task-copy span {
  color: #86928a;
  font-size: 11px;
}

.task-copy small {
  color: #6d7d74;
  font-size: 10px;
  line-height: 1.55;
}

.test-summary {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  margin-bottom: 14px;
}

.test-summary span {
  padding: 7px 10px;
  border-radius: 8px;
  color: #728078;
  background: #f3f6f4;
  font-size: 11px;
}

.test-summary b {
  color: #31463a;
}

.test-summary b.danger {
  color: #a64e49;
}

.report-main {
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.report-main b {
  color: #32463b;
  font-size: 12px;
}

.report-main span {
  color: #89948e;
  font-size: 10px;
}

.report-items {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}

.report-items span {
  padding: 4px 7px;
  border-radius: 6px;
  color: #4f6759;
  background: #eef5f1;
  font-size: 10px;
}

.report-items span.failed {
  color: #9e4844;
  background: #fbecea;
}

.release-card dl {
  display: grid;
  gap: 10px;
  margin: 17px 0;
}

.release-card dl div {
  display: grid;
  grid-template-columns: 100px minmax(0, 1fr);
  gap: 12px;
}

.release-card dt {
  color: #8a958f;
  font-size: 11px;
}

.release-card dd {
  margin: 0;
  color: #3c5145;
  font-size: 12px;
}

.shipment-card {
  margin-top: 14px;
}

.quota-row {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-top: 14px;
}

.quota-track {
  height: 6px;
  flex: 1;
  overflow: hidden;
  border-radius: 999px;
  background: #e4ece7;
}

.quota-track i {
  display: block;
  height: 100%;
  border-radius: 999px;
  background: var(--brand);
  transition: width 0.24s ease;
}

.quota-row span {
  color: #5c6b63;
  font-size: 11px;
  font-weight: 620;
  white-space: nowrap;
}

.danger-zone {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 20px;
  margin-top: 20px;
  padding: 16px;
  border: 1px solid #efdedb;
  border-radius: 12px;
  background: #fffafa;
}

.danger-zone b {
  color: #6c4d49;
  font-size: 12px;
}

.danger-zone p {
  margin: 4px 0 0;
  color: #967d78;
  font-size: 11px;
}

.danger-zone > div:last-child {
  display: flex;
  flex: 0 0 auto;
  gap: 8px;
}

.history-item {
  display: flex;
  flex-direction: column;
  gap: 5px;
  padding: 3px 0 8px;
}

.history-item b {
  color: #3f5047;
  font-size: 12px;
}

.history-item span {
  color: #8a958f;
  font-size: 10px;
}

.form-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0 14px;
}

.task-context {
  margin-bottom: 14px;
  padding: 12px;
  border-radius: 9px;
  background: #f6f9f7;
}

.task-context b {
  color: #3b5044;
  font-size: 12px;
}

.task-context p {
  margin: 5px 0 0;
  color: #7c8881;
  font-size: 11px;
  line-height: 1.7;
}

@media (max-width: 1120px) {
  .batch-hero {
    grid-template-columns: 1fr;
  }

  .workflow-strip {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}

@media (max-width: 760px) {
  .identity-grid,
  .overview-grid,
  .release-grid,
  .evidence-facts,
  .form-grid {
    grid-template-columns: 1fr;
  }

  .workflow-strip {
    grid-template-columns: 1fr 1fr;
  }

  .workflow-step:nth-child(2n) {
    border-right: 0;
  }

  .danger-zone {
    align-items: flex-start;
    flex-direction: column;
  }
}

.release-tip {
  margin-bottom: 16px;
  padding: 10px 12px;
  border-radius: 8px;
  background: #fdf6ec;
  border: 1px solid #f5dab1;
  color: #8a6d3b;
  font-size: 12px;
  line-height: 1.7;
}

.release-tip b {
  color: #a15c00;
}

.qty-row {
  display: flex;
  gap: 8px;
  width: 100%;
}

.qty-row :deep(.el-input-number) {
  flex: 1;
}

.form-hint {
  margin-top: 4px;
  font-size: 12px;
  color: #909399;
  line-height: 1.6;
}
</style>

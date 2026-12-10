<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { CircleCheck, EditPen, Refresh, VideoPlay, View } from '@element-plus/icons-vue'
import { useRouter } from 'vue-router'
import { lotApi, operationApi } from '@/api'
import PageHeader from '@/components/PageHeader.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { useAuthStore } from '@/stores/auth'
import type { CorrectiveTaskRecord } from '@/types'
import { formatDate } from '@/utils/format'
import { dispositionHint, dispositionLabel, issueHint, issueLabel } from '@/utils/quality'

const auth = useAuthStore()
const router = useRouter()
const loading = ref(false)
const rows = ref<CorrectiveTaskRecord[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)
const status = ref('')
const submitVisible = ref(false)
const reviewVisible = ref(false)
const activeTask = ref<CorrectiveTaskRecord | null>(null)
const saving = ref(false)
const startingId = ref<number | null>(null)
const submitForm = reactive({ result: '', note: '', evidence: '' })
const reviewForm = reactive({ decision: 'approve', note: '' })

const canHandle = computed(() =>
  ['admin', 'data_steward'].includes(auth.user?.role || ''),
)
const canReview = computed(() => auth.user?.role === 'qc')

const roleLabels: Record<string, string> = {
  operator: '生产统计员',
  data_steward: '数据与检测员',
  qc: '质量放行员',
  admin: '系统管理员',
}

function statusLabel(row: CorrectiveTaskRecord) {
  if (row.status === 'closed') return '已处理'
  if (row.status === 'submitted') return '待复核'
  if (row.status === 'in_progress') return row.overdue ? '处理中 · 逾期' : '处理中'
  return row.overdue ? '待处理 · 逾期' : '待处理'
}

function statusTone(row: CorrectiveTaskRecord) {
  if (row.status === 'closed') return 'completed'
  if (row.status === 'submitted') return 'needs_review'
  if (row.status === 'in_progress') return 'processing'
  return 'waiting'
}

async function load() {
  loading.value = true
  try {
    const { data } = await operationApi.correctiveTasks({
      page: page.value,
      page_size: pageSize.value,
      status: status.value || undefined,
    })
    rows.value = data.items
    total.value = data.total
  } finally {
    loading.value = false
  }
}

async function startTask(row: CorrectiveTaskRecord) {
  startingId.value = row.id
  try {
    await lotApi.startTask(row.lot_id, row.id, {
      note: '数据员已联系现场人员开始核查',
    })
    ElMessage.success('任务已进入处理中')
    await load()
  } finally {
    startingId.value = null
  }
}

function openSubmit(row: CorrectiveTaskRecord) {
  activeTask.value = row
  submitForm.result = row.handling_result || ''
  submitForm.note = ''
  submitForm.evidence = ''
  submitVisible.value = true
}

async function submitTask() {
  if (!activeTask.value) return
  if (!submitForm.result.trim()) {
    ElMessage.warning('请填写现场核查或处理结果')
    return
  }
  saving.value = true
  try {
    await lotApi.submitTask(activeTask.value.lot_id, activeTask.value.id, {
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
    saving.value = false
  }
}

function openReview(row: CorrectiveTaskRecord) {
  activeTask.value = row
  reviewForm.decision = 'approve'
  reviewForm.note = ''
  reviewVisible.value = true
}

async function reviewTask() {
  if (!activeTask.value) return
  if (reviewForm.decision === 'return' && !reviewForm.note.trim()) {
    ElMessage.warning('退回任务必须填写原因')
    return
  }
  saving.value = true
  try {
    await lotApi.reviewTask(activeTask.value.lot_id, activeTask.value.id, {
      decision: reviewForm.decision,
      note: reviewForm.note.trim() || undefined,
    })
    ElMessage.success(reviewForm.decision === 'approve' ? '处置任务已完成' : '任务已退回重新处理')
    reviewVisible.value = false
    await load()
  } finally {
    saving.value = false
  }
}

onMounted(load)
</script>

<template>
  <div class="page-shell">
    <PageHeader
      eyebrow="问题闭环"
      title="问题处置"
      description="现场人员核查处理，数据员代录结果并提交，QC 复核通过后才算已处理。"
    >
      <el-button :icon="Refresh" :loading="loading" @click="load">刷新</el-button>
    </PageHeader>

    <section class="surface">
      <div class="surface-head">
        <div>
          <h2 class="surface-title">处置任务</h2>
          <p class="surface-subtitle">每个问题独立跟踪现场处理人、代录人、结果和复核意见</p>
        </div>
        <el-select v-model="status" clearable placeholder="全部状态" style="width: 140px" @change="load">
          <el-option label="待处理" value="open" />
          <el-option label="处理中" value="in_progress" />
          <el-option label="待复核" value="submitted" />
          <el-option label="已处理" value="closed" />
        </el-select>
      </div>

      <el-table v-loading="loading" :data="rows" size="large">
        <el-table-column label="批次 / 问题" min-width="270">
          <template #default="{ row }">
            <div class="task-main">
              <b>
                <button type="button" class="lot-link" @click="router.push(`/lots/${row.lot_id}`)">
                  {{ row.lot_no }}
                </button>
                · <el-tooltip :content="issueHint(row.issue_code)" placement="top">
                  <span class="hint-term">{{ issueLabel(row.issue_code) }}</span>
                </el-tooltip>
              </b>
              <span>{{ row.crop_name || '未设置作物' }} · {{ row.description }}</span>
            </div>
          </template>
        </el-table-column>

        <el-table-column label="责任分工" min-width="170">
          <template #default="{ row }">
            <div class="owner-cell">
              <b>{{ row.assignee_name || '待分派' }}</b>
              <span>{{ roleLabels[row.assignee_role || ''] || '待确认角色' }}</span>
            </div>
          </template>
        </el-table-column>

        <el-table-column label="处置方式" width="130">
          <template #default="{ row }">
            <el-tooltip :content="dispositionHint(row.disposition_type)" placement="top">
              <span class="disp-tag">{{ dispositionLabel(row.disposition_type) }}</span>
            </el-tooltip>
          </template>
        </el-table-column>

        <el-table-column label="期限" width="110">
          <template #default="{ row }">
            <span :class="{ overdue: row.overdue }">
              {{ row.due_date ? formatDate(row.due_date) : '未设置' }}
            </span>
          </template>
        </el-table-column>

        <el-table-column label="状态" width="128">
          <template #default="{ row }">
            <StatusBadge :status="statusTone(row)" :label="statusLabel(row)" />
          </template>
        </el-table-column>

        <el-table-column label="处理 / 复核记录" min-width="220">
          <template #default="{ row }">
            <div class="progress-cell">
              <span v-if="row.handling_result">{{ row.handling_result }}</span>
              <span v-else class="muted">尚未录入现场结果</span>
              <small v-if="row.submitted_by">
                {{ row.submitted_by }} 于 {{ formatDate(row.submitted_at, true) }} 代录提交
              </small>
              <small v-if="row.reviewed_by">
                QC {{ row.reviewed_by }}：{{ row.review_note || '复核通过' }}
              </small>
            </div>
          </template>
        </el-table-column>

        <el-table-column label="操作" width="168" fixed="right">
          <template #default="{ row }">
            <div class="action-row">
              <el-button
                v-if="canHandle && row.status === 'open'"
                link
                type="primary"
                :icon="VideoPlay"
                :loading="startingId === row.id"
                @click="startTask(row)"
              >
                开始
              </el-button>
              <el-button
                v-if="canHandle && ['open', 'in_progress'].includes(row.status)"
                link
                type="primary"
                :icon="EditPen"
                @click="openSubmit(row)"
              >
                录入结果
              </el-button>
              <el-button
                v-if="canReview && row.status === 'submitted'"
                link
                type="primary"
                :icon="CircleCheck"
                @click="openReview(row)"
              >
                复核
              </el-button>
              <el-button
                v-if="row.status === 'closed'"
                link
                :icon="View"
                @click="router.push(`/lots/${row.lot_id}`)"
              >
                查看
              </el-button>
            </div>
          </template>
        </el-table-column>
      </el-table>

      <div v-if="!rows.length" class="empty-hint">当前没有处置任务。</div>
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

    <el-dialog v-model="submitVisible" title="录入现场处理结果" width="560px">
      <div v-if="activeTask" class="task-context">
        <b>{{ activeTask.lot_no }} · {{ issueLabel(activeTask.issue_code) }}</b>
        <p>{{ activeTask.description }}</p>
        <small>现场处理人：{{ activeTask.assignee_name || '待分派' }}</small>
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
        <el-button type="primary" :loading="saving" @click="submitTask">
          提交 QC 复核
        </el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="reviewVisible" title="QC 复核处置结果" width="560px">
      <div v-if="activeTask" class="task-context">
        <b>{{ activeTask.lot_no }} · {{ issueLabel(activeTask.issue_code) }}</b>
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
        <el-button type="primary" :loading="saving" @click="reviewTask">确认复核</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.task-main,
.owner-cell,
.progress-cell {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.task-main b,
.owner-cell b {
  color: #304238;
  font-size: 12px;
}

.lot-link {
  padding: 0;
  border: 0;
  color: var(--brand);
  background: transparent;
  font: inherit;
  cursor: pointer;
}

.task-main span,
.owner-cell span,
.progress-cell span,
.progress-cell small {
  overflow: hidden;
  max-width: 420px;
  color: #87928c;
  font-size: 10px;
  line-height: 1.55;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.owner-cell span {
  color: #6f7e75;
}

.hint-term {
  border-bottom: 1px dashed #b9c5bd;
  cursor: help;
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

.overdue {
  color: #ae4f49;
  font-weight: 650;
}

.action-row {
  display: flex;
  flex-wrap: wrap;
  gap: 2px;
}

.table-footer {
  display: flex;
  justify-content: flex-end;
  padding: 16px 20px;
}

.task-context {
  margin-bottom: 14px;
  padding: 12px;
  border-radius: 9px;
  background: #f6f9f7;
}

.task-context b {
  color: #3b5044;
  font-size: 11px;
}

.task-context p {
  margin: 5px 0;
  color: #65746b;
  font-size: 11px;
  line-height: 1.7;
}

.task-context small {
  color: #87928c;
  font-size: 10px;
}
</style>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage, ElMessageBox, type UploadFile } from 'element-plus'
import { CircleCheck, Download, Plus, Refresh, Upload } from '@element-plus/icons-vue'
import { lotApi, operationApi } from '@/api'
import PageHeader from '@/components/PageHeader.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { useAuthStore } from '@/stores/auth'
import type {
  HarvestLot,
  ResidueTestReport,
  ResidueTestReportRecord,
} from '@/types'
import { formatDate } from '@/utils/format'

const auth = useAuthStore()
const route = useRoute()
const loading = ref(false)
const saving = ref(false)
const reviewing = ref(false)
const reports = ref<ResidueTestReportRecord[]>([])
const lots = ref<HarvestLot[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)
const statusFilter = ref('')
const createVisible = ref(false)
const reviewVisible = ref(false)
const reviewTarget = ref<ResidueTestReportRecord | null>(null)
const attachment = ref<File | null>(null)
const reviewForm = reactive({
  decision: 'approve' as 'approve' | 'reject',
  note: '',
})
const form = reactive({
  lot_id: null as number | null,
  report_no: '',
  lab_name: '',
  sample_no: '',
  sampled_at: '',
  sampled_by: '',
  sample_location: '',
  sampling_method: '',
  received_at: '',
  reported_at: '',
  source_type: 'lab' as 'lab' | 'rapid',
  remarks: '',
  items: [
    {
      item: '',
      result: 0,
      limit_value: 0.5,
      detection_limit: 0.01,
      unit: 'mg/kg',
      below_detection: false,
      method: '',
    },
  ],
})

const canCreate = computed(() =>
  ['admin', 'data_steward'].includes(auth.user?.role || ''),
)
const canReview = computed(() => auth.user?.role === 'qc')

async function load() {
  loading.value = true
  try {
    const [reportResult, lotResult] = await Promise.all([
      operationApi.testReports({
        page: page.value,
        page_size: pageSize.value,
        status: statusFilter.value || undefined,
      }),
      lotApi.list({ page: 1, page_size: 100 }),
    ])
    reports.value = reportResult.data.items
    total.value = reportResult.data.total
    lots.value = lotResult.data.items.filter(
      (item) => !['cancelled', 'closed'].includes(item.status),
    )
  } finally {
    loading.value = false
  }
}

function resetForm() {
  const queryLotId = Number(route.query.lot_id)
  Object.assign(form, {
    lot_id:
      lots.value.find((item) => item.id === queryLotId)?.id ||
      lots.value[0]?.id ||
      null,
    report_no: '',
    lab_name: '',
    sample_no: '',
    sampled_at: '',
    sampled_by: auth.user?.display_name || auth.user?.username || '',
    sample_location: '',
    sampling_method: '',
    received_at: '',
    reported_at: '',
    source_type: 'lab',
    remarks: '',
    items: [
      {
        item: '',
        result: 0,
        limit_value: 0.5,
        detection_limit: 0.01,
        unit: 'mg/kg',
        below_detection: false,
        method: '',
      },
    ],
  })
  attachment.value = null
}

function openCreate() {
  resetForm()
  createVisible.value = true
}

function addItem() {
  form.items.push({
    item: '',
    result: 0,
    limit_value: 0.5,
    detection_limit: 0.01,
    unit: 'mg/kg',
    below_detection: false,
    method: '',
  })
}

function removeItem(index: number) {
  if (form.items.length > 1) form.items.splice(index, 1)
}

function onAttachmentChange(file: UploadFile) {
  attachment.value = file.raw || null
}

async function createReport() {
  if (!form.lot_id) {
    ElMessage.warning('请选择采收批次')
    return
  }
  if (!form.report_no.trim() || !form.sample_no.trim()) {
    ElMessage.warning('请填写报告编号和样品编号')
    return
  }
  if (!form.items.length || form.items.some((item) => !item.item.trim() || !item.unit.trim())) {
    ElMessage.warning('检测项目名称和单位不能为空')
    return
  }
  if (!attachment.value) {
    ElMessage.warning('必须上传原始检测报告附件')
    return
  }
  saving.value = true
  try {
    const body = new FormData()
    body.append(
      'metadata',
      JSON.stringify({
        ...form,
        sampled_at: form.sampled_at || null,
        received_at: form.received_at || null,
        reported_at: form.reported_at || null,
        items: form.items.map((item) => ({
          ...item,
          result: item.below_detection ? null : item.result,
        })),
      }),
    )
    body.append('file', attachment.value)
    await lotApi.createTestReport(form.lot_id, body)
    ElMessage.success('检测报告已提交，等待 QC 复核')
    createVisible.value = false
    await load()
  } finally {
    saving.value = false
  }
}

function openReview(report: ResidueTestReportRecord, decision: 'approve' | 'reject') {
  reviewTarget.value = report
  reviewForm.decision = decision
  reviewForm.note = ''
  reviewVisible.value = true
}

async function submitReview() {
  if (!reviewTarget.value) return
  if (reviewForm.decision === 'reject' && !reviewForm.note.trim()) {
    ElMessage.warning('退回报告必须填写复核意见')
    return
  }
  reviewing.value = true
  try {
    await lotApi.reviewTestReport(reviewTarget.value.lot_id, reviewTarget.value.id, {
      decision: reviewForm.decision,
      note: reviewForm.note.trim() || undefined,
    })
    ElMessage.success(reviewForm.decision === 'approve' ? '报告已确认为有效证据' : '报告已退回')
    reviewVisible.value = false
    await load()
  } finally {
    reviewing.value = false
  }
}

async function downloadAttachment(report: ResidueTestReportRecord) {
  const { data } = await lotApi.downloadTestReport(report.lot_id, report.id)
  const url = URL.createObjectURL(data)
  const link = document.createElement('a')
  link.href = url
  link.download = report.attachment_name || `${report.report_no}.pdf`
  link.click()
  URL.revokeObjectURL(url)
}

async function rejectWithPrompt(report: ResidueTestReportRecord) {
  const result = await ElMessageBox.prompt('请填写退回原因', '退回检测报告', {
    confirmButtonText: '确认退回',
    cancelButtonText: '取消',
    inputType: 'textarea',
    inputValidator: (value) => Boolean(value?.trim()) || '退回原因不能为空',
  })
  reviewTarget.value = report
  reviewForm.decision = 'reject'
  reviewForm.note = result.value
  await submitReview()
}

function statusLabel(status: string) {
  if (status === 'pending_review') return '待 QC 复核'
  if (status === 'approved') return '复核有效'
  return '已退回'
}

function reportConclusion(report: ResidueTestReport) {
  return report.items.every((item) => item.passed) ? '未发现超标' : '存在超标项目'
}

onMounted(load)
</script>

<template>
  <div class="page-shell">
    <PageHeader
      eyebrow="检测证据"
      title="检测报告"
      description="一个批次可关联多份报告，分别记录样品信息、检测日期、多个农药项目、原始附件和 QC 复核。"
    >
      <el-button :icon="Refresh" :loading="loading" @click="load">刷新</el-button>
      <el-button v-if="canCreate" type="primary" :icon="Plus" @click="openCreate">
        新增检测报告
      </el-button>
    </PageHeader>

    <section class="surface">
      <div class="surface-head">
        <div>
          <h2 class="surface-title">报告台账</h2>
          <p class="surface-subtitle">只有经 QC 确认有效的报告才能作为放行依据</p>
        </div>
        <el-select
          v-model="statusFilter"
          clearable
          placeholder="全部复核状态"
          style="width: 160px"
          @change="page = 1; load()"
        >
          <el-option label="待 QC 复核" value="pending_review" />
          <el-option label="复核有效" value="approved" />
          <el-option label="已退回" value="rejected" />
        </el-select>
      </div>

      <el-table v-loading="loading" :data="reports" size="large">
        <el-table-column type="expand">
          <template #default="{ row }">
            <div class="report-expand">
              <div class="sample-grid">
                <div><span>样品编号</span><b>{{ row.sample_no }}</b></div>
                <div><span>抽样地点</span><b>{{ row.sample_location || '未填写' }}</b></div>
                <div><span>抽样方法</span><b>{{ row.sampling_method || '未填写' }}</b></div>
                <div><span>抽样时间</span><b>{{ row.sampled_at ? formatDate(row.sampled_at, true) : '未填写' }}</b></div>
                <div><span>报告时间</span><b>{{ row.reported_at ? formatDate(row.reported_at, true) : '未填写' }}</b></div>
                <div><span>实验室收样</span><b>{{ row.received_at ? formatDate(row.received_at, true) : '未填写' }}</b></div>
                <div><span>提交人</span><b>{{ row.submitted_by || '—' }}</b></div>
              </div>
              <el-table :data="row.items" size="small">
                <el-table-column label="农药项目" min-width="160" prop="item" />
                <el-table-column label="检测结果" width="150">
                  <template #default="{ row: item }">
                    {{ item.below_detection ? '未检出' : `${item.result ?? '—'} ${item.unit || ''}` }}
                  </template>
                </el-table-column>
                <el-table-column label="限量值" width="140">
                  <template #default="{ row: item }">{{ item.limit_value }} {{ item.unit }}</template>
                </el-table-column>
                <el-table-column label="检出限" width="140">
                  <template #default="{ row: item }">{{ item.detection_limit ?? '—' }} {{ item.unit }}</template>
                </el-table-column>
                <el-table-column label="结论" width="100">
                  <template #default="{ row: item }">
                    <StatusBadge
                      :status="item.passed ? 'allowed' : 'blocked'"
                      :label="item.passed ? '未超标' : '超标'"
                    />
                  </template>
                </el-table-column>
                <el-table-column label="检测方法" min-width="160" prop="method" />
              </el-table>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="批次 / 产地" min-width="210">
          <template #default="{ row }">
            <div class="record-main">
              <b>{{ row.lot_no }}</b>
              <span>{{ row.base_name }} · {{ row.plot_code }} · {{ row.crop_name }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="报告 / 实验室" min-width="220">
          <template #default="{ row }">
            <div class="record-main">
              <b>{{ row.report_no }}</b>
              <span>{{ row.lab_name || (row.source_type === 'rapid' ? '现场快检' : '未填写实验室') }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="检测结论" min-width="140">
          <template #default="{ row }">
            <StatusBadge
              :status="row.items.every((item: { passed: boolean }) => item.passed) ? 'allowed' : 'blocked'"
              :label="reportConclusion(row)"
            />
          </template>
        </el-table-column>
        <el-table-column label="复核状态" width="130">
          <template #default="{ row }">
            <StatusBadge
              :status="row.status === 'approved' ? 'completed' : row.status === 'rejected' ? 'blocked' : 'needs_review'"
              :label="statusLabel(row.status)"
            />
          </template>
        </el-table-column>
        <el-table-column label="检测日期" width="150">
          <template #default="{ row }">{{ row.reported_at ? formatDate(row.reported_at) : '—' }}</template>
        </el-table-column>
        <el-table-column label="操作" width="220" fixed="right">
          <template #default="{ row }">
            <el-button
              v-if="row.attachment_download_path"
              link
              type="primary"
              :icon="Download"
              @click="downloadAttachment(row)"
            >
              原文
            </el-button>
            <template v-if="canReview && row.status === 'pending_review'">
              <el-button link type="success" :icon="CircleCheck" @click="openReview(row, 'approve')">
                确认有效
              </el-button>
              <el-button link type="danger" @click="rejectWithPrompt(row)">退回</el-button>
            </template>
          </template>
        </el-table-column>
      </el-table>
      <div v-if="!reports.length" class="empty-hint">暂无检测报告。</div>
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

    <el-dialog v-model="createVisible" title="新增农药检测报告" width="940px" destroy-on-close>
      <el-form label-position="top">
        <div class="form-grid">
          <el-form-item label="采收批次" required>
            <el-select v-model="form.lot_id" filterable style="width: 100%">
              <el-option
                v-for="lot in lots"
                :key="lot.id"
                :value="lot.id"
                :label="`${lot.lot_no} · ${lot.plot_code || ''} · ${lot.crop_name || ''}`"
              />
            </el-select>
          </el-form-item>
          <el-form-item label="报告类型">
            <el-radio-group v-model="form.source_type">
              <el-radio-button value="lab">实验室报告</el-radio-button>
              <el-radio-button value="rapid">现场快检</el-radio-button>
            </el-radio-group>
          </el-form-item>
          <el-form-item label="报告编号" required>
            <el-input v-model="form.report_no" />
          </el-form-item>
          <el-form-item label="实验室名称">
            <el-input v-model="form.lab_name" :disabled="form.source_type === 'rapid'" />
          </el-form-item>
          <el-form-item label="样品编号" required>
            <el-input v-model="form.sample_no" />
          </el-form-item>
          <el-form-item label="抽样地点">
            <el-input v-model="form.sample_location" placeholder="棚号或具体位置" />
          </el-form-item>
          <el-form-item label="抽样人">
            <el-input v-model="form.sampled_by" />
          </el-form-item>
          <el-form-item label="抽样方法">
            <el-input v-model="form.sampling_method" />
          </el-form-item>
          <el-form-item label="抽样时间">
            <el-date-picker
              v-model="form.sampled_at"
              type="datetime"
              value-format="YYYY-MM-DDTHH:mm:ss"
              style="width: 100%"
            />
          </el-form-item>
          <el-form-item label="报告时间">
            <el-date-picker
              v-model="form.reported_at"
              type="datetime"
              value-format="YYYY-MM-DDTHH:mm:ss"
              style="width: 100%"
            />
          </el-form-item>
          <el-form-item label="实验室收样时间">
            <el-date-picker
              v-model="form.received_at"
              type="datetime"
              value-format="YYYY-MM-DDTHH:mm:ss"
              style="width: 100%"
            />
          </el-form-item>
        </div>

        <div class="items-heading">
          <div>
            <b>检测项目</b>
            <span>每个农药项目单独记录结果与限量</span>
          </div>
          <el-button text type="primary" :icon="Plus" @click="addItem">增加项目</el-button>
        </div>
        <div class="items-table">
          <div class="items-row items-row--head">
            <span>农药项目</span><span>结果</span><span>限量值</span>
            <span>检出限</span><span>单位</span><span>方法</span><span />
          </div>
          <div v-for="(item, index) in form.items" :key="index" class="items-row">
            <el-input v-model="item.item" placeholder="如：吡虫啉" />
            <div class="detect-cell">
              <el-checkbox v-model="item.below_detection">未检出</el-checkbox>
              <el-input-number
                v-model="item.result"
                :min="0"
                :precision="4"
                :disabled="item.below_detection"
                controls-position="right"
              />
            </div>
            <el-input-number v-model="item.limit_value" :min="0" :precision="4" controls-position="right" />
            <el-input-number v-model="item.detection_limit" :min="0" :precision="4" controls-position="right" />
            <el-input v-model="item.unit" />
            <el-input v-model="item.method" />
            <el-button text type="danger" :disabled="form.items.length === 1" @click="removeItem(index)">
              删除
            </el-button>
          </div>
        </div>

        <el-form-item label="原始检测报告附件" required>
          <el-upload
            :auto-upload="false"
            :limit="1"
            accept=".pdf,.png,.jpg,.jpeg,.webp,.docx"
            :on-change="onAttachmentChange"
          >
            <el-button :icon="Upload">选择报告文件</el-button>
            <template #tip>
              <div class="el-upload__tip">支持 PDF、图片、DOCX，不超过 10 MB</div>
            </template>
          </el-upload>
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="form.remarks" type="textarea" :rows="2" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="createReport">
          提交 QC 复核
        </el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="reviewVisible" title="QC 复核检测报告" width="540px">
      <div v-if="reviewTarget" class="review-context">
        <b>{{ reviewTarget.report_no }} · {{ reviewTarget.lot_no }}</b>
        <p>
          {{ reviewTarget.items.length }} 项检测 ·
          {{ reportConclusion(reviewTarget) }}
        </p>
      </div>
      <el-form label-position="top">
        <el-form-item label="复核意见">
          <el-input
            v-model="reviewForm.note"
            type="textarea"
            :rows="3"
            :placeholder="reviewForm.decision === 'reject' ? '必须填写退回原因' : '可填写复核说明'"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="reviewVisible = false">取消</el-button>
        <el-button
          :type="reviewForm.decision === 'approve' ? 'success' : 'danger'"
          :loading="reviewing"
          @click="submitReview"
        >
          {{ reviewForm.decision === 'approve' ? '确认报告有效' : '确认退回' }}
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.record-main {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.record-main b {
  color: #304238;
  font-size: 12px;
}

.record-main span {
  color: #8d9791;
  font-size: 11px;
}

.report-expand {
  padding: 10px 22px 18px 54px;
  background: #fbfcfb;
}

.sample-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px;
  margin-bottom: 12px;
}

.sample-grid div {
  display: flex;
  flex-direction: column;
  gap: 3px;
  padding: 9px 10px;
  border-radius: 8px;
  background: #f3f6f4;
}

.sample-grid span {
  color: #89948e;
  font-size: 10px;
}

.sample-grid b {
  color: #3b4e43;
  font-size: 11px;
}

.table-footer {
  display: flex;
  justify-content: flex-end;
  padding: 16px 20px;
}

.form-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0 14px;
}

.items-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin: 4px 0 10px;
}

.items-heading > div {
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.items-heading b {
  color: #33483c;
  font-size: 13px;
}

.items-heading span {
  color: #8a958f;
  font-size: 10px;
}

.items-table {
  display: grid;
  gap: 7px;
  margin-bottom: 16px;
}

.items-row {
  display: grid;
  grid-template-columns: 1.2fr 1.1fr 0.85fr 0.85fr 0.55fr 1.1fr 48px;
  gap: 7px;
  align-items: center;
}

.items-row--head {
  color: #7f8b84;
  font-size: 10px;
}

.detect-cell {
  display: grid;
  gap: 4px;
}

.review-context {
  margin-bottom: 14px;
  padding: 12px;
  border-radius: 9px;
  background: #f5f8f6;
}

.review-context b {
  color: #35493e;
  font-size: 12px;
}

.review-context p {
  margin: 5px 0 0;
  color: #7f8c84;
  font-size: 11px;
}

@media (max-width: 900px) {
  .items-row {
    grid-template-columns: 1fr 1fr;
  }

  .items-row--head {
    display: none;
  }

  .sample-grid,
  .form-grid {
    grid-template-columns: 1fr;
  }
}
</style>

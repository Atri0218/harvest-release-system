<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { ArrowRight, Plus, Refresh } from '@element-plus/icons-vue'
import { lotApi } from '@/api'
import PageHeader from '@/components/PageHeader.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { useAuthStore } from '@/stores/auth'
import type { CropCycle, HarvestLot } from '@/types'
import { formatDate } from '@/utils/format'

const router = useRouter()
const auth = useAuthStore()
const loading = ref(false)
const createVisible = ref(false)
const createLoading = ref(false)
const lots = ref<HarvestLot[]>([])
const cycles = ref<CropCycle[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)
const statusFilter = ref('')
const dateRange = ref<[string, string] | null>(null)
const form = reactive({
  lot_no: '',
  crop_cycle_id: null as number | null,
  planned_harvest_date: '',
})

const canCreate = computed(() =>
  ['admin', 'qc', 'operator'].includes(auth.user?.role || ''),
)

async function load() {
  loading.value = true
  try {
    const { data } = await lotApi.list({
      page: page.value,
      page_size: pageSize.value,
      status: statusFilter.value || undefined,
      start_date: dateRange.value?.[0],
      end_date: dateRange.value?.[1],
    })
    lots.value = data.items
    total.value = data.total
  } finally {
    loading.value = false
  }
}

async function loadCycles() {
  const { data } = await lotApi.cycles()
  cycles.value = data
}

function newLotNo() {
  const day = new Date().toISOString().slice(0, 10).replaceAll('-', '')
  return `H-${day}-${String(Date.now()).slice(-3)}`
}

function openCreate() {
  form.lot_no = newLotNo()
  form.crop_cycle_id = cycles.value[0]?.id || null
  form.planned_harvest_date = ''
  createVisible.value = true
}

async function create() {
  if (!form.lot_no || !form.crop_cycle_id || !form.planned_harvest_date) {
    ElMessage.warning('请完整填写批次信息')
    return
  }
  createLoading.value = true
  try {
    const { data } = await lotApi.create({
      lot_no: form.lot_no,
      crop_cycle_id: form.crop_cycle_id,
      planned_harvest_date: form.planned_harvest_date,
    })
    ElMessage.success('采收批次已创建')
    createVisible.value = false
    router.push(`/lots/${data.id}`)
  } finally {
    createLoading.value = false
  }
}

function openLot(row: HarvestLot) {
  router.push(`/lots/${row.id}`)
}

function nextAction(row: HarvestLot) {
  if (['cancelled', 'closed'].includes(row.status)) return '流程已结束'
  if (!row.latest_check) return '执行自动核查'
  if (row.latest_check.gate_status !== 'allowed') return '处理核查问题'
  if (row.status === 'pending_release') return '等待 QC 签字放行'
  if (row.status === 'released') return '核对并签发合格证'
  if (row.status === 'suspended') return '重新核查并恢复放行'
  return '查看批次全流程'
}

function issueCount(row: HarvestLot) {
  return row.latest_check?.issues_json.length || 0
}

onMounted(async () => {
  await Promise.all([load(), loadCycles()])
})
</script>

<template>
  <div class="page-shell">
    <PageHeader
      eyebrow="采收放行主线"
      title="采收批次"
      description="这里负责找到批次；打开批次后，在同一个工作台完成证据核对、问题处置、放行和开证。"
    >
      <el-button :icon="Refresh" :loading="loading" @click="load">刷新</el-button>
      <el-button v-if="canCreate" type="primary" :icon="Plus" @click="openCreate">
        新建批次
      </el-button>
    </PageHeader>

    <section class="process-guide">
      <div>
        <span>01</span>
        <b>建立批次</b>
        <small>选择地块、作物茬口和计划采收日</small>
      </div>
      <i><ArrowRight /></i>
      <div>
        <span>02</span>
        <b>核对证据</b>
        <small>用药、登记证、间隔期和检测结果</small>
      </div>
      <i><ArrowRight /></i>
      <div>
        <span>03</span>
        <b>问题闭环</b>
        <small>处理阻断问题并重新核查</small>
      </div>
      <i><ArrowRight /></i>
      <div>
        <span>04</span>
        <b>放行开证</b>
        <small>QC 签字放行后签发合格证</small>
      </div>
    </section>

    <section class="surface batch-table">
      <div class="surface-head">
        <div>
          <h2 class="surface-title">批次清单</h2>
          <p class="surface-subtitle">核查结论和批次状态分开显示，核查记录只追加不覆盖</p>
        </div>
        <div class="toolbar">
          <el-select
            v-model="statusFilter"
            clearable
            placeholder="全部状态"
            style="width: 130px"
            @change="load"
          >
            <el-option label="草稿" value="planned" />
            <el-option label="待放行" value="pending_release" />
            <el-option label="已放行" value="released" />
            <el-option label="已暂停" value="suspended" />
            <el-option label="已取消" value="cancelled" />
          </el-select>
          <el-date-picker
            v-model="dateRange"
            type="daterange"
            value-format="YYYY-MM-DD"
            start-placeholder="开始日期"
            end-placeholder="结束日期"
            style="width: 240px"
            @change="load"
          />
        </div>
      </div>

      <el-table
        v-loading="loading"
        :data="lots"
        size="large"
        row-class-name="clickable-row"
        @row-click="openLot"
      >
        <el-table-column label="批次 / 产地" min-width="220">
          <template #default="{ row }">
            <div class="lot-cell">
              <b>{{ row.lot_no }}</b>
              <span>
                {{ row.base_name || '未关联基地' }} · {{ row.plot_code || '未关联地块' }}
              </span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="作物 / 茬口" min-width="150">
          <template #default="{ row }">
            {{ row.crop_name || '未设置作物' }}
            <span class="muted"> · {{ row.plot_name || '未设置棚号' }}</span>
          </template>
        </el-table-column>
        <el-table-column label="计划采收" width="120">
          <template #default="{ row }">{{ formatDate(row.planned_harvest_date) }}</template>
        </el-table-column>
        <el-table-column label="核查结论" width="150">
          <template #default="{ row }">
            <div v-if="row.latest_check" class="check-cell">
              <StatusBadge :status="row.latest_check.gate_status" />
              <small v-if="issueCount(row)">{{ issueCount(row) }} 个问题</small>
            </div>
            <span v-else class="muted">尚未核查</span>
          </template>
        </el-table-column>
        <el-table-column label="批次状态" width="118">
          <template #default="{ row }"><StatusBadge :status="row.status" /></template>
        </el-table-column>
        <el-table-column label="当前下一步" min-width="180">
          <template #default="{ row }">
            <span class="next-action">{{ nextAction(row) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="124" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" :icon="ArrowRight" @click.stop="openLot(row)">
              打开流程
            </el-button>
          </template>
        </el-table-column>
      </el-table>
      <div v-if="!lots.length" class="empty-hint">
        暂无采收批次。请先建立种植茬口，再创建待核查批次。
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

    <el-dialog v-model="createVisible" title="新建采收批次" width="540px">
      <el-form label-position="top">
        <el-form-item label="批次号" required>
          <el-input v-model="form.lot_no" maxlength="32" />
        </el-form-item>
        <el-form-item label="种植茬口" required>
          <el-select
            v-model="form.crop_cycle_id"
            placeholder="选择地块与作物"
            style="width: 100%"
          >
            <el-option
              v-for="cycle in cycles"
              :key="cycle.id"
              :value="cycle.id"
              :label="`${cycle.base_name || ''} ${cycle.plot_code || ''} · ${cycle.crop_name} · ${cycle.season}`"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="计划采收日" required>
          <el-date-picker
            v-model="form.planned_harvest_date"
            type="date"
            value-format="YYYY-MM-DD"
            placeholder="选择日期"
            style="width: 100%"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createVisible = false">取消</el-button>
        <el-button type="primary" :loading="createLoading" @click="create">
          创建并进入流程
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.process-guide {
  display: grid;
  align-items: center;
  grid-template-columns: minmax(0, 1fr) 24px minmax(0, 1fr) 24px minmax(0, 1fr) 24px minmax(0, 1fr);
  gap: 10px;
  padding: 16px 18px;
  border: 1px solid #dfe8e2;
  border-radius: 14px;
  background: #f8faf8;
}

.process-guide div {
  display: grid;
  grid-template-columns: 30px minmax(0, 1fr);
  gap: 2px 10px;
}

.process-guide span {
  grid-row: span 2;
  display: grid;
  width: 30px;
  height: 30px;
  place-items: center;
  border-radius: 9px;
  color: var(--brand);
  background: var(--brand-soft);
  font-size: 10px;
  font-weight: 750;
}

.process-guide b {
  color: #33473c;
  font-size: 12px;
}

.process-guide small {
  color: #8a958f;
  font-size: 11px;
}

.process-guide > i {
  display: grid;
  place-items: center;
  color: #aeb8b2;
}

.process-guide svg {
  width: 14px;
}

.batch-table {
  overflow: hidden;
}

.batch-table :deep(.clickable-row) {
  cursor: pointer;
}

.lot-cell,
.check-cell {
  display: flex;
  flex-direction: column;
  gap: 4px;
  align-items: flex-start;
}

.lot-cell b {
  color: #263a30;
  font-size: 13px;
}

.lot-cell span,
.check-cell small {
  color: #89948e;
  font-size: 11px;
}

.next-action {
  color: #3c5f50;
  font-size: 12px;
  font-weight: 620;
}

.table-footer {
  display: flex;
  justify-content: flex-end;
  padding: 16px 20px;
}

@media (max-width: 980px) {
  .process-guide {
    grid-template-columns: 1fr 1fr;
  }

  .process-guide > i {
    display: none;
  }
}

@media (max-width: 620px) {
  .process-guide {
    grid-template-columns: 1fr;
  }
}
</style>

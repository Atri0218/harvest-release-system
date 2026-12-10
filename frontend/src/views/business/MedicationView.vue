<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Aim, DataAnalysis, Plus, Refresh } from '@element-plus/icons-vue'
import { registrationApi, sprayApi } from '@/api'
import PageHeader from '@/components/PageHeader.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { useAuthStore } from '@/stores/auth'
import type { CropCycle, PesticideRegistration, SprayEvent } from '@/types'
import { formatDate } from '@/utils/format'

const auth = useAuthStore()
const route = useRoute()
const router = useRouter()
const loading = ref(false)
const saving = ref(false)
const rows = ref<SprayEvent[]>([])
const cycles = ref<CropCycle[]>([])
const registrations = ref<PesticideRegistration[]>([])
const dialogVisible = ref(false)
const editing = ref<SprayEvent | null>(null)
const selectedCycle = ref<number | null>(null)
const form = reactive({
  crop_cycle_id: null as number | null,
  spray_date: '',
  raw_text: '',
  operator: '',
  items: [{ reg_no_confirmed: '', dose: 0, dose_unit: 'ml/亩' }],
})

const canCreate = computed(() => ['admin', 'qc', 'operator'].includes(auth.user?.role || ''))
const visibleRows = computed(() =>
  selectedCycle.value ? rows.value.filter((row) => row.crop_cycle_id === selectedCycle.value) : rows.value,
)

async function load() {
  loading.value = true
  try {
    const [sprayResult, cycleResult, registrationResult] = await Promise.all([
      sprayApi.list(),
      registrationApi.cycles(),
      registrationApi.list(),
    ])
    rows.value = sprayResult.data
    cycles.value = cycleResult.data
    registrations.value = registrationResult.data
  } finally {
    loading.value = false
  }
}

function cycleLabel(cycle: CropCycle) {
  return `${cycle.plot_code || ''} · ${cycle.crop_name} · ${cycle.season}`
}

function openCreate(row?: SprayEvent) {
  editing.value = row || null
  Object.assign(form, {
    crop_cycle_id: row?.crop_cycle_id || cycles.value[0]?.id || null,
    spray_date: row?.spray_date || new Date().toISOString().slice(0, 10),
    raw_text: row?.raw_text || '',
    operator: row?.operator || auth.user?.username || '',
    items: row?.items.length
      ? row.items.map((item) => ({ reg_no_confirmed: item.reg_no_confirmed || '', dose: Number(item.dose || 0), dose_unit: item.dose_unit || 'ml/亩' }))
      : [{ reg_no_confirmed: registrations.value[0]?.registration_no || '', dose: 0, dose_unit: 'ml/亩' }],
  })
  dialogVisible.value = true
}

function addItem() {
  form.items.push({ reg_no_confirmed: '', dose: 0, dose_unit: 'ml/亩' })
}

function removeItem(index: number) {
  if (form.items.length > 1) form.items.splice(index, 1)
}

async function submit() {
  if (!form.crop_cycle_id || !form.spray_date || !form.raw_text.trim()) {
    ElMessage.warning('请填写茬口、施药日期和原始记录')
    return
  }
  saving.value = true
  try {
    const payload = {
      ...form,
      items: form.items.filter((item) => item.reg_no_confirmed || item.dose),
    }
    if (editing.value) await sprayApi.update(editing.value.id, payload)
    else await sprayApi.create(payload)
    ElMessage.success(editing.value ? '施药记录已修正' : '施药记录已保存')
    dialogVisible.value = false
    await load()
  } finally {
    saving.value = false
  }
}

async function remove(row: SprayEvent) {
  await ElMessageBox.confirm(`删除施药记录“${row.raw_text}”？相关批次会进入重新核查。`, '删除施药记录', {
    type: 'warning',
    confirmButtonText: '删除',
    cancelButtonText: '取消',
  })
  await sprayApi.remove(row.id)
  ElMessage.success('施药记录已删除')
  await load()
}

onMounted(async () => {
  await load()
  const cycleId = Number(route.query.cycle)
  if (Number.isFinite(cycleId) && cycles.value.some((item) => item.id === cycleId)) {
    selectedCycle.value = cycleId
  }
})
</script>

<template>
  <div class="page-shell">
    <PageHeader
      eyebrow="植保与生产"
      title="用药记录"
      description="保留原始施药文本与逐项登记证证据，后续核查只读取已确认明细。"
    >
      <el-button :icon="DataAnalysis" @click="router.push('/test-reports')">检测报告</el-button>
      <el-button :icon="Refresh" :loading="loading" @click="load">刷新</el-button>
      <el-button v-if="canCreate" type="primary" :icon="Plus" @click="openCreate()">录入用药</el-button>
    </PageHeader>

    <section class="surface">
      <div class="surface-head">
        <div>
          <h2 class="surface-title">施药记录</h2>
          <p class="surface-subtitle">原始文本与明细不可被登记证改版覆盖</p>
        </div>
        <el-select v-model="selectedCycle" clearable placeholder="全部茬口" style="width: 250px">
          <el-option v-for="cycle in cycles" :key="cycle.id" :value="cycle.id" :label="cycleLabel(cycle)" />
        </el-select>
      </div>
      <el-table v-loading="loading" :data="visibleRows" size="large">
        <el-table-column label="施药记录" min-width="310">
          <template #default="{ row }">
            <div class="spray-main">
              <b>{{ row.raw_text }}</b>
              <span>{{ row.operator || '未记录操作人' }} · {{ formatDate(row.spray_date) }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="确认明细" min-width="250">
          <template #default="{ row }">
            <div class="item-tags">
              <span v-for="item in row.items" :key="item.id">
                {{ item.reg_no_confirmed || '待确认证号' }}
                <small>{{ item.dose ?? '?' }} {{ item.dose_unit || '' }}</small>
              </span>
              <span v-if="!row.items.length" class="muted">尚无明细</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="110">
          <template #default="{ row }">
            <StatusBadge :status="row.status === 'confirmed' ? 'completed' : 'needs_review'" :label="row.status === 'confirmed' ? '已确认' : '待补全'" />
          </template>
        </el-table-column>
        <el-table-column label="录入时间" width="160">
          <template #default="{ row }">{{ formatDate(row.created_at, true) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="120">
          <template #default="{ row }">
            <el-button v-if="canCreate" link type="primary" @click="openCreate(row)">修正</el-button>
            <el-button v-if="canCreate" link type="danger" @click="remove(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
      <div v-if="!visibleRows.length" class="empty-hint">暂无用药记录。</div>
    </section>

    <el-dialog v-model="dialogVisible" :title="editing ? '人工修正用药事件' : '录入用药事件'" width="720px">
      <el-form label-position="top">
        <div class="form-grid">
          <el-form-item label="种植茬口" required>
            <el-select v-model="form.crop_cycle_id" style="width: 100%">
              <el-option v-for="cycle in cycles" :key="cycle.id" :value="cycle.id" :label="cycleLabel(cycle)" />
            </el-select>
          </el-form-item>
          <el-form-item label="施药日期" required>
            <el-date-picker v-model="form.spray_date" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
          </el-form-item>
        </div>
        <el-form-item label="原始记录" required>
          <el-input v-model="form.raw_text" type="textarea" :rows="3" placeholder="保留现场原始描述" />
        </el-form-item>
        <div class="items-heading">
          <b>施药明细</b>
          <el-button text type="primary" :icon="Plus" @click="addItem">增加一项</el-button>
        </div>
        <div v-for="(item, index) in form.items" :key="index" class="item-row">
          <el-select v-model="item.reg_no_confirmed" filterable placeholder="登记证号" style="flex: 1">
            <el-option
              v-for="registration in registrations"
              :key="registration.id"
              :value="registration.registration_no"
              :label="`${registration.registration_no} · ${registration.pesticide_name}`"
            />
          </el-select>
          <el-input-number v-model="item.dose" :min="0" :precision="2" />
          <el-input v-model="item.dose_unit" style="width: 100px" />
          <el-button text type="danger" @click="removeItem(index)">移除</el-button>
        </div>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :icon="Aim" :loading="saving" @click="submit">保存记录</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.spray-main {
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.spray-main b {
  overflow: hidden;
  max-width: 520px;
  color: #304238;
  font-size: 12px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.spray-main span {
  color: #8e9892;
  font-size: 9px;
}

.item-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}

.item-tags > span {
  padding: 4px 7px;
  border-radius: 6px;
  color: #4e6659;
  background: #f1f5f2;
  font-size: 9px;
}

.item-tags small {
  margin-left: 4px;
  color: #89938d;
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
  margin-bottom: 8px;
  color: #3b4d42;
  font-size: 12px;
}

.item-row {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 9px;
}

@media (max-width: 760px) {
  .form-grid {
    grid-template-columns: 1fr;
  }

  .item-row {
    align-items: stretch;
    flex-direction: column;
  }
}
</style>

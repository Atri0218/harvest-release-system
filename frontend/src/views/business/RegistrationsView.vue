<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Plus, Refresh } from '@element-plus/icons-vue'
import { registrationApi } from '@/api'
import PageHeader from '@/components/PageHeader.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { useAuthStore } from '@/stores/auth'
import type { PesticideRegistration } from '@/types'
import { CROP_OPTIONS, cropName } from '@/utils/crops'
import { formatDate } from '@/utils/format'

const auth = useAuthStore()
const loading = ref(false)
const saving = ref(false)
const rows = ref<PesticideRegistration[]>([])
const dialogVisible = ref(false)
const editing = ref<PesticideRegistration | null>(null)
const form = reactive({
  registration_no: '',
  pesticide_name: '',
  label_version: '',
  effective_from: '',
  effective_to: '',
  approved_crops: ['CUCUMBER'] as string[],
  phi_days: { CUCUMBER: 7 } as Record<string, number>,
  max_times_per_season: 1,
  max_dose_per_mu: 0,
  dose_unit: 'ml/亩',
  clause_text: '',
  source: '',
})

const canCreate = computed(() => ['admin', 'data_steward'].includes(auth.user?.role || ''))

const phiRows = computed(() =>
  form.approved_crops.map((code) => ({ code, name: cropName(code), days: form.phi_days[code] ?? 7 })),
)

function keepPhiInSync() {
  const next: Record<string, number> = {}
  form.approved_crops.forEach((code) => {
    next[code] = form.phi_days[code] ?? 7
  })
  form.phi_days = next
}

function setPhiDays(code: string, days: number | undefined) {
  form.phi_days[code] = days ?? 0
}

async function load() {
  loading.value = true
  try {
    const { data } = await registrationApi.list()
    rows.value = data
  } finally {
    loading.value = false
  }
}

function openCreate(row?: PesticideRegistration) {
  editing.value = row || null
  Object.assign(form, {
    registration_no: row?.registration_no || '',
    pesticide_name: row?.pesticide_name || '',
    label_version: row?.label_version || '',
    effective_from: row?.effective_from || '',
    effective_to: row?.effective_to || '',
    approved_crops: row ? [...row.approved_crops] : ['CUCUMBER'],
    phi_days: row ? { ...row.phi_days_by_crop } : { CUCUMBER: 7 },
    max_times_per_season: row?.max_times_per_season || 1,
    max_dose_per_mu: Number(row?.max_dose_per_mu || 0),
    dose_unit: row?.dose_unit || 'ml/亩',
    clause_text: row?.clause_text || '',
    source: row?.source || '',
  })
  keepPhiInSync()
  dialogVisible.value = true
}

async function submit() {
  if (!form.registration_no || !form.pesticide_name || !form.label_version || !form.effective_from) {
    ElMessage.warning('请填写登记证号、药品名称、版本和生效日期')
    return
  }
  if (!form.approved_crops.length) {
    ElMessage.warning('请至少选择一个核准作物')
    return
  }
  const phiDays: Record<string, number> = {}
  form.approved_crops.forEach((code) => {
    phiDays[code] = form.phi_days[code] ?? 0
  })
  saving.value = true
  try {
    const payload = {
      registration_no: form.registration_no,
      pesticide_name: form.pesticide_name,
      label_version: form.label_version,
      effective_from: form.effective_from,
      effective_to: form.effective_to || null,
      revoked_at: null,
      approved_crops: form.approved_crops,
      phi_days_by_crop: phiDays,
      max_times_per_season: form.max_times_per_season,
      max_dose_per_mu: form.max_dose_per_mu,
      dose_unit: form.dose_unit,
      clause_text: form.clause_text || null,
      source: form.source || null,
    }
    if (editing.value) await registrationApi.update(editing.value.id, payload)
    else await registrationApi.create(payload)
    ElMessage.success(editing.value ? '新版本已创建' : '登记证版本已新增')
    dialogVisible.value = false
    await load()
  } finally {
    saving.value = false
  }
}

async function revoke(row: PesticideRegistration) {
  const result = await ElMessageBox.prompt(
    `撤销 ${row.registration_no} ${row.label_version}。请输入撤销原因：`,
    '撤销登记证版本',
    {
      type: 'warning',
      confirmButtonText: '确认撤销',
      cancelButtonText: '取消',
      inputPattern: /\S{2,}/,
      inputErrorMessage: '请填写撤销原因',
    },
  )
  await registrationApi.revoke(row.id, {
    revoked_at: new Date().toISOString().slice(0, 10),
    reason: result.value,
  })
  ElMessage.success('登记证版本已撤销')
  await load()
}

onMounted(load)
</script>

<template>
  <div class="page-shell">
    <PageHeader
      eyebrow="数据与检测"
      title="农药登记证"
      description="按登记证号和标签版本保存时态证据，历史施药快照不会随新版标签变化。"
    >
      <el-button :icon="Refresh" :loading="loading" @click="load">刷新</el-button>
      <el-button v-if="canCreate" type="primary" :icon="Plus" @click="openCreate()">新增版本</el-button>
    </PageHeader>

    <section class="surface">
      <div class="surface-head">
        <div>
          <h2 class="surface-title">登记证版本</h2>
          <p class="surface-subtitle">版本记录不可覆盖，撤销与失效通过业务日期表达</p>
        </div>
        <span class="muted">{{ rows.length }} 个版本</span>
      </div>
      <el-table v-loading="loading" :data="rows" size="large">
        <el-table-column label="登记证 / 农药" min-width="230">
          <template #default="{ row }">
            <div class="reg-cell">
              <b>{{ row.registration_no }}</b>
              <span>{{ row.pesticide_name }} · {{ row.label_version }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="有效日期" width="190">
          <template #default="{ row }">{{ formatDate(row.effective_from) }} 至 {{ row.effective_to ? formatDate(row.effective_to) : '长期' }}</template>
        </el-table-column>
        <el-table-column label="核准作物" min-width="170">
          <template #default="{ row }">
            <span v-for="code in row.approved_crops" :key="code" class="crop-tag">{{ cropName(code) }}</span>
            <span v-if="!row.approved_crops.length" class="muted">—</span>
          </template>
        </el-table-column>
        <el-table-column label="间隔期" width="170">
          <template #default="{ row }">
            <span v-for="(days, code) in row.phi_days_by_crop" :key="code" class="phi-tag">
              {{ cropName(code) }} {{ days }} 天
            </span>
          </template>
        </el-table-column>
        <el-table-column label="剂量 / 次数" width="150">
          <template #default="{ row }">{{ row.max_dose_per_mu ?? '—' }} {{ row.dose_unit || '' }} · {{ row.max_times_per_season ?? '—' }} 次</template>
        </el-table-column>
        <el-table-column label="状态" width="110">
          <template #default="{ row }">
            <StatusBadge :status="row.revoked_at ? 'blocked' : 'completed'" :label="row.revoked_at ? '已撤销' : '有效记录'" />
          </template>
        </el-table-column>
      <el-table-column label="操作" width="145">
        <template #default="{ row }">
          <el-button v-if="canCreate" link type="primary" @click="openCreate(row)">新版本</el-button>
          <el-button v-if="canCreate && !row.revoked_at" link type="danger" @click="revoke(row)">撤销</el-button>
        </template>
      </el-table-column>
      </el-table>
      <div v-if="!rows.length" class="empty-hint">暂无登记证资料。</div>
    </section>

    <el-dialog v-model="dialogVisible" :title="editing ? '基于当前版本新增登记证版本' : '新增登记证版本'" width="680px">
      <el-form label-position="top">
        <div class="form-grid">
          <el-form-item label="登记证号" required><el-input v-model="form.registration_no" /></el-form-item>
          <el-form-item label="农药名称" required><el-input v-model="form.pesticide_name" /></el-form-item>
          <el-form-item label="标签版本" required><el-input v-model="form.label_version" /></el-form-item>
          <el-form-item label="生效日期" required><el-date-picker v-model="form.effective_from" type="date" value-format="YYYY-MM-DD" style="width: 100%" /></el-form-item>
          <el-form-item label="失效日期"><el-date-picker v-model="form.effective_to" type="date" value-format="YYYY-MM-DD" style="width: 100%" /></el-form-item>
          <el-form-item label="剂量单位"><el-input v-model="form.dose_unit" /></el-form-item>
          <el-form-item label="最大剂量"><el-input-number v-model="form.max_dose_per_mu" :min="0" :precision="2" style="width: 100%" /></el-form-item>
          <el-form-item label="最大施药次数"><el-input-number v-model="form.max_times_per_season" :min="1" style="width: 100%" /></el-form-item>
        </div>
        <el-form-item label="核准作物（可多选）" required>
          <el-select
            v-model="form.approved_crops"
            multiple
            filterable
            style="width: 100%"
            placeholder="选择该登记证核准的作物"
            @change="keepPhiInSync"
          >
            <el-option v-for="crop in CROP_OPTIONS" :key="crop.code" :value="crop.code" :label="crop.name" />
          </el-select>
        </el-form-item>
        <el-form-item label="作物安全间隔期（天）">
          <div v-if="!phiRows.length" class="muted">先选择核准作物，再填写各作物的间隔期。</div>
          <div v-else class="phi-editor">
            <div v-for="row in phiRows" :key="row.code" class="phi-row">
              <span class="phi-crop">{{ row.name }}</span>
              <el-input-number
                :model-value="row.days"
                :min="0"
                :max="90"
                size="small"
                @update:model-value="(value: number | undefined) => setPhiDays(row.code, value)"
              />
              <span class="muted">天</span>
            </div>
          </div>
        </el-form-item>
        <el-form-item label="登记证条款摘录"><el-input v-model="form.clause_text" type="textarea" :rows="3" /></el-form-item>
        <el-form-item label="资料来源"><el-input v-model="form.source" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="submit">保存版本</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.reg-cell {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.reg-cell b {
  color: #304238;
  font-size: 12px;
}

.reg-cell span {
  color: #8c9791;
  font-size: 9px;
}

.crop-tag {
  display: inline-block;
  margin: 2px 4px 2px 0;
  padding: 3px 7px;
  border-radius: 5px;
  color: #4b6353;
  background: #eef4ef;
  font-size: 10px;
}

.phi-editor {
  display: flex;
  flex-wrap: wrap;
  gap: 10px 18px;
  width: 100%;
}

.phi-row {
  display: flex;
  align-items: center;
  gap: 6px;
}

.phi-crop {
  min-width: 42px;
  color: #3b4d42;
  font-size: 12px;
}

.phi-tag {
  display: inline-block;
  margin: 2px 4px 2px 0;
  padding: 3px 6px;
  border-radius: 5px;
  color: #536a5d;
  background: #edf4f0;
  font-size: 9px;
}

.form-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0 14px;
}

@media (max-width: 760px) {
  .form-grid {
    grid-template-columns: 1fr;
  }
}
</style>

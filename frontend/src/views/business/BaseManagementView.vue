<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Plus, Refresh } from '@element-plus/icons-vue'
import { registrationApi } from '@/api'
import PageHeader from '@/components/PageHeader.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { useAuthStore } from '@/stores/auth'
import type { CropCycle, CropVarietyProfile, Plot, Site } from '@/types'
import { CROP_OPTIONS } from '@/utils/crops'
import { formatDate } from '@/utils/format'

const auth = useAuthStore()
const loading = ref(false)
const activeTab = ref('sites')
const sites = ref<Site[]>([])
const plots = ref<Plot[]>([])
const cycles = ref<CropCycle[]>([])
const profiles = ref<CropVarietyProfile[]>([])
const profileLoadError = ref('')
const siteDialog = ref(false)
const plotDialog = ref(false)
const cycleDialog = ref(false)
const profileDialog = ref(false)
const saving = ref(false)
const editingSite = ref<Site | null>(null)
const editingPlot = ref<Plot | null>(null)
const editingCycle = ref<CropCycle | null>(null)
const editingProfile = ref<CropVarietyProfile | null>(null)
const siteForm = reactive({
  base_code: '',
  base_name: '',
  status: 1,
  address: '',
  contact_name: '',
  contact_phone: '',
  credit_code: '',
})
const plotForm = reactive({ base_id: null as number | null, plot_code: '', name: '', area_mu: 0, status: 1 })
const cycleForm = reactive({
  plot_id: null as number | null,
  variety_profile_id: null as number | null,
  crop_code: '',
  crop_name: '',
  crop_category: '蔬菜',
  variety: '',
  season: '',
  plant_date: '',
  planned_harvest_date: '',
})
const profileForm = reactive({
  crop_code: '',
  crop_name: '',
  variety: '',
  cultivation_type: 'greenhouse',
  maturity_basis: 'transplant',
  maturity_days_min: 30,
  maturity_days_max: 45,
  harvest_type: 'single',
  season: '不限',
  region: '安徽省太和县',
  source_doc: '',
  source_page: '',
  source_version: 'v1',
  status: 1,
  notes: '',
})

const canSite = computed(() => auth.user?.role === 'admin')
const canOperate = computed(() => ['admin', 'operator'].includes(auth.user?.role || ''))
const canProfiles = computed(() =>
  ['admin', 'data_steward'].includes(auth.user?.role || ''),
)
const filteredProfiles = computed(() =>
  profiles.value.filter(
    (item) => !cycleForm.crop_code || item.crop_code === cycleForm.crop_code,
  ),
)

async function load() {
  loading.value = true
  try {
    const [siteResult, plotResult, cycleResult] = await Promise.allSettled([
      registrationApi.sites(),
      registrationApi.plots(),
      registrationApi.cycles(),
    ])
    if (siteResult.status === 'fulfilled') sites.value = siteResult.value.data
    if (plotResult.status === 'fulfilled') plots.value = plotResult.value.data
    if (cycleResult.status === 'fulfilled') cycles.value = cycleResult.value.data
  } finally {
    loading.value = false
  }
}

async function loadProfiles() {
  try {
    const token = localStorage.getItem('harvest_token') || ''
    const base = import.meta.env.VITE_API_BASE_URL || '/api/v1'
    const response = await fetch(`${base}/master-data/variety-profiles?status=1`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
      cache: 'no-store',
    })
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}`)
    }
    profiles.value = await response.json()
    profileLoadError.value = ''
  } catch (error) {
    // 品种档案独立加载，不能影响基地、地块和茬口展示。
    profiles.value = []
    profileLoadError.value =
      error instanceof Error ? `品种档案加载失败：${error.message}` : '品种档案加载失败'
  }
}

async function refreshAll() {
  await Promise.all([load(), loadProfiles()])
}

function siteName(id: number) {
  return sites.value.find((item) => item.id === id)?.base_name || '未知基地'
}

function plotName(id: number) {
  return plots.value.find((item) => item.id === id)?.name || '未知地块'
}

function openSite(row?: Site) {
  editingSite.value = row || null
  Object.assign(siteForm, row
    ? {
        base_code: row.base_code,
        base_name: row.base_name,
        status: row.status,
        address: row.address || '',
        contact_name: row.contact_name || '',
        contact_phone: row.contact_phone || '',
        credit_code: row.credit_code || '',
      }
    : {
        base_code: '',
        base_name: '',
        status: 1,
        address: '',
        contact_name: '',
        contact_phone: '',
        credit_code: '',
      })
  siteDialog.value = true
}

function openPlot(row?: Plot) {
  editingPlot.value = row || null
  Object.assign(plotForm, row
    ? { base_id: row.base_id, plot_code: row.plot_code, name: row.name, area_mu: Number(row.area_mu || 0), status: row.status }
    : { base_id: sites.value[0]?.id || null, plot_code: '', name: '', area_mu: 0, status: 1 })
  plotDialog.value = true
}

function openCycle(row?: CropCycle) {
  editingCycle.value = row || null
  Object.assign(cycleForm, row
    ? {
        plot_id: row.plot_id,
        variety_profile_id: row.variety_profile_id,
        crop_code: row.crop_code,
        crop_name: row.crop_name,
        crop_category: row.crop_category || '蔬菜',
        variety: row.variety || '',
        season: row.season,
        plant_date: row.plant_date || '',
        planned_harvest_date: row.planned_harvest_date || '',
      }
    : {
        plot_id: plots.value[0]?.id || null,
        variety_profile_id: null,
        crop_code: '',
        crop_name: '',
        crop_category: '蔬菜',
        variety: '',
        season: '',
        plant_date: '',
        planned_harvest_date: '',
      })
  cycleDialog.value = true
}

function profileLabel(id: number | null) {
  const profile = profiles.value.find((item) => item.id === id)
  return profile
    ? `${profile.variety} · ${profile.maturity_days_min}–${profile.maturity_days_max} 天`
    : '未关联品种档案'
}

function applyProfile(profileId: number | null) {
  const profile = profiles.value.find((item) => item.id === profileId)
  if (!profile) return
  cycleForm.crop_code = profile.crop_code
  cycleForm.crop_name = profile.crop_name
  cycleForm.variety = profile.variety
  if (!cycleForm.season || cycleForm.season === '不限') {
    cycleForm.season = profile.season
  }
}

function openProfile(row?: CropVarietyProfile) {
  editingProfile.value = row || null
  Object.assign(
    profileForm,
    row
      ? {
          crop_code: row.crop_code,
          crop_name: row.crop_name,
          variety: row.variety,
          cultivation_type: row.cultivation_type,
          maturity_basis: row.maturity_basis,
          maturity_days_min: row.maturity_days_min,
          maturity_days_max: row.maturity_days_max,
          harvest_type: row.harvest_type,
          season: row.season,
          region: row.region,
          source_doc: row.source_doc,
          source_page: row.source_page || '',
          source_version: row.source_version,
          status: row.status,
          notes: row.notes || '',
        }
      : {
          crop_code: '',
          crop_name: '',
          variety: '',
          cultivation_type: 'greenhouse',
          maturity_basis: 'transplant',
          maturity_days_min: 30,
          maturity_days_max: 45,
          harvest_type: 'single',
          season: '不限',
          region: '安徽省太和县',
          source_doc: '',
          source_page: '',
          source_version: 'v1',
          status: 1,
          notes: '',
        },
  )
  profileDialog.value = true
}

async function saveProfile() {
  if (
    !profileForm.crop_code ||
    !profileForm.crop_name.trim() ||
    !profileForm.variety.trim() ||
    !profileForm.source_doc.trim()
  ) {
    ElMessage.warning('请填写作物、品种和数据来源')
    return
  }
  if (profileForm.maturity_days_min > profileForm.maturity_days_max) {
    ElMessage.warning('成熟周期下限不能大于上限')
    return
  }
  saving.value = true
  try {
    if (editingProfile.value) {
      await registrationApi.updateVarietyProfile(editingProfile.value.id, profileForm)
    } else {
      await registrationApi.createVarietyProfile(profileForm)
    }
    ElMessage.success(editingProfile.value ? '品种档案已更新' : '品种档案已创建')
    profileDialog.value = false
    await refreshAll()
  } finally {
    saving.value = false
  }
}

async function disableProfile(row: CropVarietyProfile) {
  await ElMessageBox.confirm(`停用品种档案“${row.crop_name} · ${row.variety}”？`, '停用品种档案', {
    type: 'warning',
  })
  await registrationApi.disableVarietyProfile(row.id)
  ElMessage.success('品种档案已停用')
  await refreshAll()
}

function onCropPicked(code: string) {
  const option = CROP_OPTIONS.find((item) => item.code === code)
  if (option) cycleForm.crop_name = option.name
  cycleForm.variety_profile_id = null
}

async function saveSite() {
  saving.value = true
  try {
    if (editingSite.value) await registrationApi.updateSite(editingSite.value.id, siteForm)
    else await registrationApi.createSite(siteForm)
    siteDialog.value = false
    ElMessage.success(editingSite.value ? '基地已更新' : '基地已创建')
    await load()
  } finally { saving.value = false }
}

async function savePlot() {
  saving.value = true
  try {
    if (editingPlot.value) await registrationApi.updatePlot(editingPlot.value.id, plotForm)
    else await registrationApi.createPlot(plotForm)
    plotDialog.value = false
    ElMessage.success(editingPlot.value ? '地块已更新' : '地块已创建')
    await load()
  } finally { saving.value = false }
}

async function saveCycle() {
  saving.value = true
  try {
    const payload = { ...cycleForm, plant_date: cycleForm.plant_date || null, planned_harvest_date: cycleForm.planned_harvest_date || null }
    if (editingCycle.value) await registrationApi.updateCycle(editingCycle.value.id, payload)
    else await registrationApi.createCycle(payload)
    cycleDialog.value = false
    ElMessage.success(editingCycle.value ? '茬口已更新' : '茬口已创建')
    await load()
  } finally { saving.value = false }
}

async function disable(kind: 'site' | 'plot') {
  const id = kind === 'site' ? editingSite.value?.id : editingPlot.value?.id
  if (!id) return
  await ElMessageBox.confirm('停用后新业务不能继续选择，历史数据会保留。确认停用？', '停用基础资料', { type: 'warning' })
  if (kind === 'site') await registrationApi.disableSite(id)
  else await registrationApi.disablePlot(id)
  ElMessage.success('已停用')
  await load()
}

async function deleteCycle(row: CropCycle) {
  await ElMessageBox.confirm(`删除茬口“${row.crop_name} · ${row.season}”？`, '删除茬口', { type: 'warning' })
  await registrationApi.deleteCycle(row.id)
  ElMessage.success('茬口已删除')
  await load()
}

onMounted(async () => {
  await auth.refreshMe().catch(() => undefined)
  await refreshAll()
})
</script>

<template>
  <div class="page-shell">
    <PageHeader eyebrow="基础资料" title="基地与地块" description="维护基地、地块和种植茬口，为用药与批次建立稳定的业务上下文。">
      <el-button :icon="Refresh" :loading="loading" @click="refreshAll">刷新</el-button>
    </PageHeader>

    <el-tabs v-model="activeTab">
      <el-tab-pane label="基地" name="sites">
        <section class="surface">
          <div class="surface-head">
            <div><h2 class="surface-title">基地列表</h2><p class="surface-subtitle">基地范围用于业务数据隔离</p></div>
            <el-button v-if="canSite" type="primary" :icon="Plus" @click="openSite()">新增基地</el-button>
          </div>
          <el-table v-loading="loading" :data="sites" size="large">
            <el-table-column label="基地编码" width="150" prop="base_code" />
            <el-table-column label="基地名称" min-width="220" prop="base_name" />
            <el-table-column label="产地地址" min-width="260">
              <template #default="{ row }">
                <span v-if="row.address">{{ row.address }}</span>
                <span v-else class="missing-hint">未填写，无法开证</span>
              </template>
            </el-table-column>
            <el-table-column label="生产者" width="140">
              <template #default="{ row }">
                {{ row.contact_name || '—' }}
                <small v-if="row.contact_phone">{{ row.contact_phone }}</small>
              </template>
            </el-table-column>
            <el-table-column label="状态" width="110"><template #default="{ row }"><StatusBadge :status="row.status ? 'completed' : 'cancelled'" :label="row.status ? '启用' : '停用'" /></template></el-table-column>
            <el-table-column label="操作" width="120"><template #default="{ row }"><el-button v-if="canSite" link type="primary" @click="openSite(row)">编辑</el-button></template></el-table-column>
          </el-table>
        </section>
      </el-tab-pane>

      <el-tab-pane label="地块" name="plots">
        <section class="surface">
          <div class="surface-head">
            <div><h2 class="surface-title">地块列表</h2><p class="surface-subtitle">地块编号在同一基地内唯一</p></div>
            <el-button v-if="canOperate" type="primary" :icon="Plus" @click="openPlot()">新增地块</el-button>
          </div>
          <el-table v-loading="loading" :data="plots" size="large">
            <el-table-column label="基地" min-width="150"><template #default="{ row }">{{ siteName(row.base_id) }}</template></el-table-column>
            <el-table-column label="地块编号" width="130" prop="plot_code" />
            <el-table-column label="名称" min-width="170" prop="name" />
            <el-table-column label="面积（亩）" width="120" prop="area_mu" />
            <el-table-column label="状态" width="100"><template #default="{ row }"><StatusBadge :status="row.status ? 'completed' : 'cancelled'" :label="row.status ? '启用' : '停用'" /></template></el-table-column>
            <el-table-column label="操作" width="100"><template #default="{ row }"><el-button v-if="canOperate" link type="primary" @click="openPlot(row)">编辑</el-button></template></el-table-column>
          </el-table>
        </section>
      </el-tab-pane>

      <el-tab-pane label="种植茬口" name="cycles">
        <section class="surface">
          <div class="surface-head">
            <div><h2 class="surface-title">种植茬口</h2><p class="surface-subtitle">记录稳定作物编码、品种和一季种植周期</p></div>
            <el-button v-if="canOperate" type="primary" :icon="Plus" @click="openCycle()">新增茬口</el-button>
          </div>
          <el-table v-loading="loading" :data="cycles" size="large">
            <el-table-column label="基地 / 地块" min-width="180"><template #default="{ row }">{{ row.base_name }} · {{ row.plot_code }}</template></el-table-column>
            <el-table-column label="作物" min-width="160"><template #default="{ row }"><b class="crop">{{ row.crop_name }}</b><small>{{ row.crop_category || '蔬菜' }}</small></template></el-table-column>
            <el-table-column label="品种" width="110" prop="variety" />
            <el-table-column label="茬口" min-width="150" prop="season" />
            <el-table-column label="定植日" width="120"><template #default="{ row }">{{ formatDate(row.plant_date) }}</template></el-table-column>
            <el-table-column label="计划采收" width="120"><template #default="{ row }">{{ formatDate(row.planned_harvest_date) }}</template></el-table-column>
            <el-table-column label="品种成熟档案" min-width="180">
              <template #default="{ row }">
                <span v-if="row.variety_profile_id">{{ profileLabel(row.variety_profile_id) }}</span>
                <span v-else class="missing-hint">未关联</span>
              </template>
            </el-table-column>
            <el-table-column label="操作" width="150">
              <template #default="{ row }">
                <el-button v-if="canOperate" link type="primary" @click="openCycle(row)">编辑</el-button>
                <el-button v-if="canOperate" link type="danger" @click="deleteCycle(row)">删除</el-button>
              </template>
            </el-table-column>
          </el-table>
        </section>
      </el-tab-pane>

      <el-tab-pane label="品种成熟周期" name="profiles">
        <section class="surface">
          <div class="surface-head">
            <div>
              <h2 class="surface-title">作物品种成熟周期</h2>
              <p class="surface-subtitle">多个茬口引用同一品种档案，预测只读取已启用且已维护来源的数据</p>
            </div>
            <el-button v-if="canProfiles" type="primary" :icon="Plus" @click="openProfile()">
              新增品种档案
            </el-button>
          </div>
          <el-alert
            v-if="profileLoadError"
            :title="profileLoadError"
            type="error"
            :closable="false"
            show-icon
          />
          <el-table v-loading="loading" :data="profiles" size="large">
            <el-table-column label="作物 / 品种" min-width="180">
              <template #default="{ row }">
                <b class="crop">{{ row.crop_name }} · {{ row.variety }}</b>
                <small>{{ row.crop_code }}</small>
              </template>
            </el-table-column>
            <el-table-column label="栽培 / 起点" min-width="160">
              <template #default="{ row }">
                {{ row.cultivation_type === 'open_field' ? '露地' : row.cultivation_type === 'both' ? '露地/大棚' : '大棚' }}
                · {{ row.maturity_basis === 'sowing' ? '播种日起' : '定植日起' }}
              </template>
            </el-table-column>
            <el-table-column label="成熟周期" width="130">
              <template #default="{ row }">{{ row.maturity_days_min }}–{{ row.maturity_days_max }} 天</template>
            </el-table-column>
            <el-table-column label="采收类型" width="110">
              <template #default="{ row }">{{ row.harvest_type === 'continuous' ? '连续采收' : '一次性采收' }}</template>
            </el-table-column>
            <el-table-column label="季节 / 区域" min-width="180">
              <template #default="{ row }">{{ row.season }} · {{ row.region }}</template>
            </el-table-column>
            <el-table-column label="数据来源" min-width="220">
              <template #default="{ row }">
                <div class="profile-source">
                  <span>{{ row.source_doc }}</span>
                  <small>{{ row.source_page ? `第 ${row.source_page} 页 · ` : '' }}{{ row.source_version }}</small>
                </div>
              </template>
            </el-table-column>
            <el-table-column label="操作" width="150">
              <template #default="{ row }">
                <el-button v-if="canProfiles" link type="primary" @click="openProfile(row)">编辑</el-button>
                <el-button v-if="canProfiles" link type="danger" @click="disableProfile(row)">停用</el-button>
              </template>
            </el-table-column>
          </el-table>
          <div v-if="!profiles.length" class="empty-hint">暂无品种成熟周期档案。</div>
        </section>
      </el-tab-pane>
    </el-tabs>

    <el-dialog v-model="siteDialog" :title="editingSite ? '编辑基地' : '新增基地'" width="520px">
      <el-form label-position="top">
        <el-form-item label="基地编码"><el-input v-model="siteForm.base_code" /></el-form-item>
        <el-form-item label="基地名称"><el-input v-model="siteForm.base_name" /></el-form-item>
        <el-form-item label="产地地址">
          <el-input v-model="siteForm.address" placeholder="省 + 市 + 县 + 乡镇 + 村，合格证载明用" />
        </el-form-item>
        <el-form-item label="生产者">
          <el-input v-model="siteForm.contact_name" placeholder="合格证载明的生产者姓名" />
        </el-form-item>
        <el-form-item label="联系电话">
          <el-input v-model="siteForm.contact_phone" placeholder="对外公开的联系电话" />
        </el-form-item>
        <el-form-item label="信用代码">
          <el-input v-model="siteForm.credit_code" placeholder="统一社会信用代码，个体可留空" />
        </el-form-item>
        <el-form-item label="启用"><el-switch v-model="siteForm.status" :active-value="1" :inactive-value="0" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button v-if="editingSite" type="danger" plain @click="disable('site')">停用</el-button>
        <el-button @click="siteDialog = false">取消</el-button><el-button type="primary" :loading="saving" @click="saveSite">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="plotDialog" :title="editingPlot ? '编辑地块' : '新增地块'" width="520px">
      <el-form label-position="top">
        <el-form-item label="所属基地"><el-select v-model="plotForm.base_id" style="width:100%"><el-option v-for="site in sites" :key="site.id" :value="site.id" :label="site.base_name" /></el-select></el-form-item>
        <div class="form-grid">
          <el-form-item label="地块编号"><el-input v-model="plotForm.plot_code" /></el-form-item>
          <el-form-item label="名称"><el-input v-model="plotForm.name" /></el-form-item>
          <el-form-item label="面积（亩）"><el-input-number v-model="plotForm.area_mu" :min="0" :precision="2" style="width:100%" /></el-form-item>
          <el-form-item label="启用"><el-switch v-model="plotForm.status" :active-value="1" :inactive-value="0" /></el-form-item>
        </div>
      </el-form>
      <template #footer>
        <el-button v-if="editingPlot" type="danger" plain @click="disable('plot')">停用</el-button>
        <el-button @click="plotDialog = false">取消</el-button><el-button type="primary" :loading="saving" @click="savePlot">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="cycleDialog" :title="editingCycle ? '编辑茬口' : '新增茬口'" width="620px">
      <el-form label-position="top">
        <el-form-item label="所属地块"><el-select v-model="cycleForm.plot_id" style="width:100%"><el-option v-for="plot in plots" :key="plot.id" :value="plot.id" :label="`${siteName(plot.base_id)} · ${plot.plot_code} · ${plot.name}`" /></el-select></el-form-item>
        <el-form-item label="品种成熟周期档案">
          <el-select
            v-model="cycleForm.variety_profile_id"
            clearable
            filterable
            style="width:100%"
            placeholder="选择档案后自动带入作物和品种"
            @change="applyProfile"
          >
            <el-option
              v-for="profile in filteredProfiles"
              :key="profile.id"
              :value="profile.id"
              :label="`${profile.crop_name} · ${profile.variety} · ${profile.season} · ${profile.maturity_days_min}-${profile.maturity_days_max}天`"
            />
          </el-select>
        </el-form-item>
        <div class="form-grid">
          <el-form-item label="作物">
            <el-select v-model="cycleForm.crop_code" filterable style="width:100%" @change="onCropPicked">
              <el-option v-for="crop in CROP_OPTIONS" :key="crop.code" :value="crop.code" :label="crop.name" />
            </el-select>
          </el-form-item>
          <el-form-item label="作物名称"><el-input v-model="cycleForm.crop_name" /></el-form-item>
          <el-form-item label="作物分类"><el-input v-model="cycleForm.crop_category" /></el-form-item>
          <el-form-item label="品种"><el-input v-model="cycleForm.variety" /></el-form-item>
          <el-form-item label="茬口"><el-input v-model="cycleForm.season" /></el-form-item>
          <el-form-item label="定植日"><el-date-picker v-model="cycleForm.plant_date" type="date" value-format="YYYY-MM-DD" style="width:100%" /></el-form-item>
          <el-form-item label="计划采收日"><el-date-picker v-model="cycleForm.planned_harvest_date" type="date" value-format="YYYY-MM-DD" style="width:100%" /></el-form-item>
        </div>
      </el-form>
      <template #footer><el-button @click="cycleDialog = false">取消</el-button><el-button type="primary" :loading="saving" @click="saveCycle">保存</el-button></template>
    </el-dialog>

    <el-dialog v-model="profileDialog" :title="editingProfile ? '编辑品种成熟周期' : '新增品种成熟周期'" width="760px">
      <el-form label-position="top">
        <div class="form-grid">
          <el-form-item label="作物" required>
            <el-select v-model="profileForm.crop_code" filterable style="width:100%" @change="(code: string) => { const crop = CROP_OPTIONS.find((item) => item.code === code); if (crop) profileForm.crop_name = crop.name }">
              <el-option v-for="crop in CROP_OPTIONS" :key="crop.code" :value="crop.code" :label="crop.name" />
            </el-select>
          </el-form-item>
          <el-form-item label="作物名称" required><el-input v-model="profileForm.crop_name" /></el-form-item>
          <el-form-item label="品种" required><el-input v-model="profileForm.variety" /></el-form-item>
          <el-form-item label="栽培方式">
            <el-select v-model="profileForm.cultivation_type" style="width:100%">
              <el-option label="大棚" value="greenhouse" />
              <el-option label="露地" value="open_field" />
              <el-option label="露地/大棚" value="both" />
            </el-select>
          </el-form-item>
          <el-form-item label="生育起点">
            <el-select v-model="profileForm.maturity_basis" style="width:100%">
              <el-option label="播种日" value="sowing" />
              <el-option label="定植日" value="transplant" />
            </el-select>
          </el-form-item>
          <el-form-item label="采收类型">
            <el-select v-model="profileForm.harvest_type" style="width:100%">
              <el-option label="一次性采收" value="single" />
              <el-option label="连续采收" value="continuous" />
            </el-select>
          </el-form-item>
          <el-form-item label="成熟周期下限（天）" required>
            <el-input-number v-model="profileForm.maturity_days_min" :min="1" :max="1000" style="width:100%" />
          </el-form-item>
          <el-form-item label="成熟周期上限（天）" required>
            <el-input-number v-model="profileForm.maturity_days_max" :min="1" :max="1000" style="width:100%" />
          </el-form-item>
          <el-form-item label="适用季节"><el-input v-model="profileForm.season" /></el-form-item>
          <el-form-item label="适用区域"><el-input v-model="profileForm.region" /></el-form-item>
        </div>
        <div class="form-grid">
          <el-form-item label="来源文档" required><el-input v-model="profileForm.source_doc" /></el-form-item>
          <el-form-item label="页码/章节"><el-input v-model="profileForm.source_page" /></el-form-item>
          <el-form-item label="来源版本"><el-input v-model="profileForm.source_version" /></el-form-item>
          <el-form-item label="状态">
            <el-switch v-model="profileForm.status" :active-value="1" :inactive-value="0" active-text="启用" inactive-text="停用" />
          </el-form-item>
        </div>
        <el-form-item label="备注"><el-input v-model="profileForm.notes" type="textarea" :rows="2" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="profileDialog = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="saveProfile">保存品种档案</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.crop {
  display: block;
  color: #31453a;
  font-size: 12px;
}
.crop + small {
  color: #929c96;
  font-size: 9px;
}
.form-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0 14px;
}
@media (max-width: 760px) {
  .form-grid { grid-template-columns: 1fr; }
}
.missing-hint {
  color: #b88230;
  font-size: 12px;
}

.profile-source {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.profile-source span {
  color: #34493d;
  font-size: 12px;
}

.profile-source small {
  color: #7f8b84;
  font-size: 10px;
}
</style>

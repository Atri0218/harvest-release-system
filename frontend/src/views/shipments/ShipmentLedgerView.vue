<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Plus, Refresh, Van } from '@element-plus/icons-vue'
import { shipmentApi } from '@/api'
import PageHeader from '@/components/PageHeader.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { useAuthStore } from '@/stores/auth'
import type { CertificateLedger, PendingShipment, ShipmentRecord, ShipmentStats } from '@/types'
import { formatDate } from '@/utils/format'

const CONSIGNEE_TYPES: Record<string, string> = {
  wholesale_market: '批发市场',
  supermarket: '商超',
  processor: '加工企业',
  restaurant: '餐饮',
  retail: '零售门店',
  ecommerce: '电商仓',
  other: '其他',
}

const router = useRouter()
const auth = useAuthStore()
const loading = ref(false)
const rows = ref<ShipmentRecord[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)
const stats = ref<ShipmentStats | null>(null)
const statusFilter = ref('')
const typeFilter = ref('')
const keyword = ref('')
const dateRange = ref<[string, string] | null>(null)

const createVisible = ref(false)
const createSaving = ref(false)
const pending = ref<PendingShipment[]>([])
const pendingLoading = ref(false)
const form = reactive({
  certificate_id: null as number | null,
  shipped_at: new Date().toISOString().slice(0, 10),
  quantity: null as number | null,
  consignee_name: '',
  consignee_type: 'wholesale_market',
  consignee_contact: '',
  consignee_phone: '',
  destination: '',
  transport_no: '',
  remark: '',
})

const ledgerVisible = ref(false)
const ledgerLoading = ref(false)
const ledger = ref<CertificateLedger | null>(null)

const canCreate = computed(() =>
  ['admin', 'qc', 'operator'].includes(auth.user?.role || ''),
)
const canVoid = computed(() => ['admin', 'qc'].includes(auth.user?.role || ''))

const selected = computed(() => pending.value.find((item) => item.certificate_id === form.certificate_id) || null)
const remaining = computed(() => {
  const value = selected.value?.remaining_quantity
  return value == null ? null : Number(value)
})
const progress = computed(() => {
  const row = selected.value
  if (!row?.quantity) return 0
  const qty = Number(row.quantity)
  if (!qty) return 0
  return Math.min(100, Math.round((Number(row.shipped_quantity) / qty) * 100))
})

async function load() {
  loading.value = true
  try {
    const { data } = await shipmentApi.list({
      page: page.value,
      page_size: pageSize.value,
      status: statusFilter.value || undefined,
      consignee_type: typeFilter.value || undefined,
      consignee_keyword: keyword.value || undefined,
      start_date: dateRange.value?.[0],
      end_date: dateRange.value?.[1],
    })
    rows.value = data.items
    total.value = data.total
  } finally {
    loading.value = false
  }
}

async function loadStats() {
  const { data } = await shipmentApi.stats()
  stats.value = data
}

async function loadPending() {
  pendingLoading.value = true
  try {
    const { data } = await shipmentApi.pending()
    pending.value = data
  } finally {
    pendingLoading.value = false
  }
}

async function refreshAll() {
  await Promise.all([load(), loadStats()])
}

function openCreate() {
  form.certificate_id = null
  form.shipped_at = new Date().toISOString().slice(0, 10)
  form.quantity = null
  form.consignee_name = ''
  form.consignee_type = 'wholesale_market'
  form.consignee_contact = ''
  form.consignee_phone = ''
  form.destination = ''
  form.transport_no = ''
  form.remark = ''
  createVisible.value = true
  loadPending()
}

function onCertificateChange(value: number | null) {
  const row = pending.value.find((item) => item.certificate_id === value)
  form.quantity = row?.remaining_quantity ? Number(row.remaining_quantity) : null
}

async function submit() {
  if (!form.certificate_id) {
    ElMessage.warning('请选择要出库的合格证')
    return
  }
  if (!form.quantity || form.quantity <= 0) {
    ElMessage.warning('请填写出库数量')
    return
  }
  if (!form.consignee_name.trim()) {
    ElMessage.warning('请填写收货方名称')
    return
  }
  createSaving.value = true
  try {
    const { data } = await shipmentApi.create({
      certificate_id: form.certificate_id,
      shipped_at: form.shipped_at,
      quantity: form.quantity,
      quantity_unit: selected.value?.quantity_unit || '公斤',
      consignee_name: form.consignee_name.trim(),
      consignee_type: form.consignee_type,
      consignee_contact: form.consignee_contact || null,
      consignee_phone: form.consignee_phone || null,
      destination: form.destination || null,
      transport_no: form.transport_no || null,
      remark: form.remark || null,
    })
    ElMessage.success(`出库单已登记：${data.shipment_no}`)
    createVisible.value = false
    page.value = 1
    await refreshAll()
  } finally {
    createSaving.value = false
  }
}

async function voidShipment(row: ShipmentRecord) {
  try {
    const { value } = await ElMessageBox.prompt(
      `作废后出库量会退回证面额度，单据保留可追溯。请填写作废原因：`,
      `作废出库单 ${row.shipment_no}`,
      {
        confirmButtonText: '确认作废',
        cancelButtonText: '取消',
        inputPlaceholder: '例如：收货方取消订单 / 数量录错',
        inputValidator: (value: string) => (value && value.trim().length >= 2 ? true : '请填写作废原因'),
      },
    )
    await shipmentApi.void(row.id, { reason: value.trim() })
    ElMessage.success('出库单已作废')
    await refreshAll()
  } catch {
    // 用户取消 prompt 时 ElMessageBox 会 reject('cancel')，这里不需要再提示
  }
}

async function openLedger(row: ShipmentRecord) {
  ledgerVisible.value = true
  ledgerLoading.value = true
  ledger.value = null
  try {
    const { data } = await shipmentApi.ledger(row.certificate_id)
    ledger.value = data
  } finally {
    ledgerLoading.value = false
  }
}

function openCertificate(lotId: number | null) {
  if (lotId) router.push(`/lots/${lotId}/certificate`)
}

function applyFilter() {
  page.value = 1
  load()
}

onMounted(refreshAll)
</script>

<template>
  <div class="page-shell">
    <PageHeader
      eyebrow="证货去向"
      title="出库去向"
      description="合格证只管能不能出，这里接着记「出了多少、发给谁、去了哪」。累计出库量不得超过证面数量，作废即退回额度。"
    >
      <el-button :icon="Refresh" :loading="loading" @click="refreshAll">刷新</el-button>
      <el-button v-if="canCreate" type="primary" :icon="Plus" @click="openCreate">
        登记出库
      </el-button>
    </PageHeader>

    <section class="metric-row">
      <div class="metric-card">
        <span>今日出库单</span>
        <strong>{{ stats?.today_count ?? 0 }}</strong>
        <small>张单据</small>
      </div>
      <div class="metric-card">
        <span>今日出库量</span>
        <strong class="tabular">{{ stats?.today_quantity ?? '0.00' }}</strong>
        <small>公斤</small>
      </div>
      <div class="metric-card">
        <span>待出库证书</span>
        <strong>{{ stats?.pending_certificates ?? 0 }}</strong>
        <small>已开证未出完</small>
      </div>
      <div class="metric-card">
        <span>累计出库量</span>
        <strong class="tabular">{{ stats?.total_shipped ?? '0.00' }}</strong>
        <small>公斤</small>
      </div>
    </section>

    <section class="surface ledger-table">
      <div class="surface-head">
        <div>
          <h2 class="surface-title">出库台账</h2>
          <p class="surface-subtitle">
            每一条都挂在某张合格证下，监管抽查时可顺着单据回查证面与检测证据
          </p>
        </div>
        <div class="toolbar">
          <el-input
            v-model="keyword"
            clearable
            placeholder="收货方关键字"
            style="width: 160px"
            @change="applyFilter"
          />
          <el-select
            v-model="typeFilter"
            clearable
            placeholder="收货方类型"
            style="width: 130px"
            @change="applyFilter"
          >
            <el-option
              v-for="(label, key) in CONSIGNEE_TYPES"
              :key="key"
              :label="label"
              :value="key"
            />
          </el-select>
          <el-select
            v-model="statusFilter"
            clearable
            placeholder="全部状态"
            style="width: 120px"
            @change="applyFilter"
          >
            <el-option label="已出库" value="shipped" />
            <el-option label="已作废" value="voided" />
          </el-select>
          <el-date-picker
            v-model="dateRange"
            type="daterange"
            value-format="YYYY-MM-DD"
            start-placeholder="开始日期"
            end-placeholder="结束日期"
            style="width: 240px"
            @change="applyFilter"
          />
        </div>
      </div>

      <el-table v-loading="loading" :data="rows" size="large" empty-text="还没有出库记录">
        <el-table-column label="出库单 / 日期" min-width="180">
          <template #default="{ row }">
            <div class="cell-stack">
              <b>{{ row.shipment_no }}</b>
              <span>{{ formatDate(row.shipped_at) }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="合格证 / 批次" min-width="180">
          <template #default="{ row }">
            <div class="cell-stack">
              <b>{{ row.cert_no || '—' }}</b>
              <span>{{ row.lot_no || '—' }} · {{ row.crop_name || '未设置作物' }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="数量" width="120">
          <template #default="{ row }">
            <span class="tabular qty">{{ row.quantity }}</span>
            <span class="muted"> {{ row.quantity_unit }}</span>
          </template>
        </el-table-column>
        <el-table-column label="收货方" min-width="190">
          <template #default="{ row }">
            <div class="cell-stack">
              <b>{{ row.consignee_name }}</b>
              <span>
                {{ CONSIGNEE_TYPES[row.consignee_type] || row.consignee_type }}
                <template v-if="row.consignee_contact"> · {{ row.consignee_contact }}</template>
              </span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="去向 / 运输" min-width="200">
          <template #default="{ row }">
            <div class="cell-stack">
              <span>{{ row.destination || '—' }}</span>
              <small v-if="row.transport_no">{{ row.transport_no }}</small>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="经办" width="96">
          <template #default="{ row }">{{ row.operator || '—' }}</template>
        </el-table-column>
        <el-table-column label="状态" width="106">
          <template #default="{ row }">
            <StatusBadge :status="row.status" />
          </template>
        </el-table-column>
        <el-table-column label="操作" width="176" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="openLedger(row)">证货去向</el-button>
            <el-button v-if="canVoid && row.status === 'shipped'" link type="danger" @click="voidShipment(row)">
              作废
            </el-button>
          </template>
        </el-table-column>
      </el-table>
      <div v-if="!rows.length && !loading" class="empty-hint">
        还没有出库记录。签发合格证后，点右上角「登记出库」把货和去向挂到证上。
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

    <el-dialog v-model="createVisible" title="登记出库" width="620px">
      <el-form label-position="top">
        <el-form-item label="出库对应的合格证" required>
          <el-select
            v-model="form.certificate_id"
            filterable
            :loading="pendingLoading"
            placeholder="选择已签发且未出完的合格证"
            style="width: 100%"
            @change="onCertificateChange"
          >
            <el-option
              v-for="item in pending"
              :key="item.certificate_id"
              :value="item.certificate_id"
              :label="`${item.cert_no} · ${item.crop_name || ''} · 剩余 ${item.remaining_quantity ?? '—'} ${item.quantity_unit}`"
            />
          </el-select>
          <div v-if="!pending.length && !pendingLoading" class="form-hint">
            没有待出库的证书：需要先完成放行并签发合格证。
          </div>
        </el-form-item>

        <div v-if="selected" class="quota-box">
          <div class="quota-box__head">
            <span>证面 {{ selected.quantity }} {{ selected.quantity_unit }}</span>
            <span class="muted">已出 {{ selected.shipped_quantity }} · 剩余 {{ selected.remaining_quantity }}</span>
          </div>
          <div class="quota-track"><i :style="{ width: `${progress}%` }" /></div>
          <small>{{ selected.base_name }} · {{ selected.plot_code }} · 批次 {{ selected.lot_no }}</small>
        </div>

        <div class="form-grid">
          <el-form-item label="出库日期" required>
            <el-date-picker
              v-model="form.shipped_at"
              type="date"
              value-format="YYYY-MM-DD"
              :disabled-date="(value: Date) => value.getTime() > Date.now()"
              style="width: 100%"
            />
          </el-form-item>
          <el-form-item label="出库数量" required>
            <el-input-number
              v-model="form.quantity"
              :min="0.01"
              :max="remaining ?? undefined"
              :precision="2"
              :step="10"
              controls-position="right"
              style="width: 100%"
            />
            <div v-if="remaining != null" class="form-hint">最多可出 {{ remaining }}</div>
          </el-form-item>
        </div>

        <div class="form-grid">
          <el-form-item label="收货方名称" required>
            <el-input v-model="form.consignee_name" maxlength="120" placeholder="例如：城北农产品批发市场" />
          </el-form-item>
          <el-form-item label="收货方类型">
            <el-select v-model="form.consignee_type" style="width: 100%">
              <el-option
                v-for="(label, key) in CONSIGNEE_TYPES"
                :key="key"
                :label="label"
                :value="key"
              />
            </el-select>
          </el-form-item>
        </div>

        <div class="form-grid">
          <el-form-item label="联系人">
            <el-input v-model="form.consignee_contact" maxlength="40" />
          </el-form-item>
          <el-form-item label="联系电话">
            <el-input v-model="form.consignee_phone" maxlength="30" />
          </el-form-item>
        </div>

        <el-form-item label="销售去向">
          <el-input v-model="form.destination" maxlength="200" placeholder="详细地址或档口，召回时按这里找人" />
        </el-form-item>

        <div class="form-grid">
          <el-form-item label="运输车牌 / 运单号">
            <el-input v-model="form.transport_no" maxlength="40" />
          </el-form-item>
          <el-form-item label="备注">
            <el-input v-model="form.remark" maxlength="500" />
          </el-form-item>
        </div>
      </el-form>
      <template #footer>
        <el-button @click="createVisible = false">取消</el-button>
        <el-button type="primary" :loading="createSaving" @click="submit">确认出库</el-button>
      </template>
    </el-dialog>

    <el-drawer v-model="ledgerVisible" title="证—货—去向" size="560px">
      <div v-loading="ledgerLoading" class="ledger">
        <template v-if="ledger">
          <div class="ledger-head">
            <div class="ledger-head__icon"><Van /></div>
            <div>
              <b>{{ ledger.cert_no }}</b>
              <small>{{ ledger.crop_name || '未设置作物' }} · 批次 {{ ledger.lot_no }} · {{ ledger.base_name }}</small>
            </div>
            <StatusBadge :status="ledger.status" />
          </div>

          <div class="ledger-metrics">
            <div>
              <span>证面数量</span>
              <strong>{{ ledger.quantity ?? '—' }}</strong>
              <small>{{ ledger.quantity_unit }}</small>
            </div>
            <div>
              <span>已出库</span>
              <strong>{{ ledger.shipped_quantity }}</strong>
              <small>{{ ledger.quantity_unit }}</small>
            </div>
            <div>
              <span>剩余可出</span>
              <strong>{{ ledger.remaining_quantity ?? '—' }}</strong>
              <small>{{ ledger.quantity_unit }}</small>
            </div>
          </div>

          <div class="ledger-section">
            <h3>收货方汇总</h3>
            <div v-if="ledger.consignee_summary.length" class="consignee-list">
              <div v-for="item in ledger.consignee_summary" :key="item.consignee_name">
                <span>{{ item.consignee_name }}</span>
                <b class="tabular">{{ item.quantity }}</b>
              </div>
            </div>
            <p v-else class="muted">还没有出库记录</p>
          </div>

          <div class="ledger-section">
            <h3>出库明细（{{ ledger.shipment_count }} 条有效）</h3>
            <div v-if="ledger.shipments.length" class="timeline">
              <div v-for="item in ledger.shipments" :key="item.id" class="timeline__row">
                <div class="timeline__dot" :class="{ 'is-void': item.status === 'voided' }" />
                <div class="timeline__body">
                  <div class="timeline__title">
                    <b>{{ item.shipment_no }}</b>
                    <StatusBadge :status="item.status" />
                  </div>
                  <div class="timeline__meta">
                    {{ formatDate(item.shipped_at) }} · {{ item.quantity }} {{ item.quantity_unit }} ·
                    {{ item.consignee_name }}（{{ CONSIGNEE_TYPES[item.consignee_type] || item.consignee_type }}）
                  </div>
                  <div v-if="item.destination" class="timeline__note">去向：{{ item.destination }}</div>
                  <div v-if="item.status === 'voided'" class="timeline__note text-danger">
                    作废原因：{{ item.voided_reason }}（{{ item.voided_by }}）
                  </div>
                </div>
              </div>
            </div>
            <p v-else class="muted">还没有出库记录</p>
          </div>

          <el-button :icon="Van" style="width: 100%" @click="openCertificate(ledger?.lot_id ?? null)">
            查看并打印本张合格证
          </el-button>
        </template>
      </div>
    </el-drawer>
  </div>
</template>

<style scoped>
.metric-row {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
}

.metric-card {
  display: grid;
  gap: 2px;
  padding: 16px 18px;
  border: 1px solid var(--line);
  border-radius: 14px;
  background: var(--surface);
}

.metric-card span {
  color: #748079;
  font-size: 12px;
  font-weight: 620;
}

.metric-card strong {
  color: #1c3128;
  font-size: 26px;
  font-weight: 700;
  line-height: 1.3;
}

.metric-card small {
  color: #96a09a;
  font-size: 11px;
}

.ledger-table {
  overflow: hidden;
}

.cell-stack {
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.cell-stack b {
  color: #263a30;
  font-size: 13px;
  font-weight: 640;
}

.cell-stack span {
  color: #7e8a84;
  font-size: 11px;
}

.cell-stack small {
  color: #96a09a;
  font-size: 11px;
}

.qty {
  color: #263a30;
  font-weight: 660;
}

.table-footer {
  display: flex;
  justify-content: flex-end;
  padding: 16px 20px;
}

.form-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 0 14px;
}

.form-hint {
  color: #96a09a;
  font-size: 11px;
  line-height: 1.6;
}

.quota-box {
  margin-bottom: 16px;
  padding: 12px 14px;
  border: 1px solid #e3ece6;
  border-radius: 12px;
  background: #f7faf8;
}

.quota-box__head {
  display: flex;
  justify-content: space-between;
  color: #33473c;
  font-size: 12px;
  font-weight: 620;
}

.quota-track {
  height: 6px;
  margin: 9px 0 7px;
  overflow: hidden;
  border-radius: 999px;
  background: #e4ece7;
}

.quota-track i {
  display: block;
  height: 100%;
  border-radius: 999px;
  background: var(--brand);
  transition: width 0.2s ease;
}

.quota-box small {
  color: #8a958f;
  font-size: 11px;
}

.ledger {
  display: flex;
  flex-direction: column;
  gap: 18px;
}

.ledger-head {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 14px;
  border: 1px solid var(--line);
  border-radius: 14px;
  background: #f8faf8;
}

.ledger-head__icon {
  display: grid;
  width: 38px;
  height: 38px;
  flex: 0 0 auto;
  place-items: center;
  border-radius: 11px;
  color: var(--brand);
  background: var(--brand-soft);
}

.ledger-head__icon :deep(svg) {
  width: 19px;
}

.ledger-head > div:nth-child(2) {
  display: flex;
  flex: 1;
  min-width: 0;
  flex-direction: column;
  gap: 3px;
}

.ledger-head b {
  color: #263a30;
  font-size: 14px;
}

.ledger-head small {
  color: #8a958f;
  font-size: 11px;
}

.ledger-metrics {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
}

.ledger-metrics div {
  padding: 12px;
  border: 1px solid var(--line);
  border-radius: 12px;
  text-align: center;
}

.ledger-metrics span {
  display: block;
  color: #748079;
  font-size: 11px;
}

.ledger-metrics strong {
  display: block;
  margin-top: 4px;
  color: #1c3128;
  font-size: 19px;
  font-variant-numeric: tabular-nums;
}

.ledger-metrics small {
  color: #96a09a;
  font-size: 10px;
}

.ledger-section h3 {
  margin: 0 0 10px;
  color: #33473c;
  font-size: 13px;
  font-weight: 660;
}

.consignee-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.consignee-list div {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 9px 12px;
  border-radius: 10px;
  background: #f7faf8;
  font-size: 12px;
}

.consignee-list b {
  color: var(--brand);
}

.timeline {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding-left: 4px;
}

.timeline__row {
  position: relative;
  display: flex;
  gap: 10px;
}

.timeline__dot {
  width: 7px;
  height: 7px;
  margin-top: 6px;
  flex: 0 0 auto;
  border-radius: 50%;
  background: var(--brand);
  box-shadow: 0 0 0 3px var(--brand-soft);
}

.timeline__dot.is-void {
  background: #b9c2bc;
  box-shadow: 0 0 0 3px #eef1ef;
}

.timeline__body {
  flex: 1;
  min-width: 0;
}

.timeline__title {
  display: flex;
  align-items: center;
  gap: 8px;
}

.timeline__title b {
  color: #263a30;
  font-size: 12px;
}

.timeline__meta,
.timeline__note {
  margin-top: 3px;
  color: #7e8a84;
  font-size: 11px;
  line-height: 1.6;
}

.text-danger {
  color: var(--danger);
}

@media (max-width: 1080px) {
  .metric-row {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 620px) {
  .metric-row,
  .form-grid {
    grid-template-columns: 1fr;
  }
}
</style>

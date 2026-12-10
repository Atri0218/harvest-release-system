<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Plus, Refresh } from '@element-plus/icons-vue'
import { useRouter } from 'vue-router'
import { lotApi, operationApi } from '@/api'
import PageHeader from '@/components/PageHeader.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import type { CertificateRecord, ResidueTestRecord } from '@/types'
import { formatDate } from '@/utils/format'
import { useAuthStore } from '@/stores/auth'

const auth = useAuthStore()
const router = useRouter()
const activeTab = ref('tests')
const loading = ref(false)
const tests = ref<ResidueTestRecord[]>([])
const certificates = ref<CertificateRecord[]>([])
const releasedLots = ref<Array<{ id: number; lot_no: string; crop_name: string | null }>>([])
const issuing = ref(false)
const canTest = computed(() => ['admin', 'qc', 'data_steward'].includes(auth.user?.role || ''))
const canIssue = computed(() => auth.user?.role === 'qc')

async function load() {
  loading.value = true
  try {
    const [testResult, certificateResult, lotResult] = await Promise.all([
      operationApi.tests({ page: 1, page_size: 100 }),
      operationApi.certificates({ page: 1, page_size: 100 }),
      lotApi.list({ page: 1, page_size: 100 }),
    ])
    tests.value = testResult.data.items
    certificates.value = certificateResult.data.items
    releasedLots.value = lotResult.data.items
      .filter((item) => item.status === 'released')
      .map((item) => ({ id: item.id, lot_no: item.lot_no, crop_name: item.crop_name }))
  } finally {
    loading.value = false
  }
}

function openTest() {
  router.push('/test-reports')
}

async function issueCertificate() {
  if (!releasedLots.value.length) {
    ElMessage.warning('当前没有已人工放行的批次')
    return
  }
  const lotNo = (
    await ElMessageBox.prompt(
      `可开证批次：${releasedLots.value.map((item) => item.lot_no).join('、')}`,
      '签发合格证',
      {
        confirmButtonText: '核对并签发',
        cancelButtonText: '取消',
        inputPlaceholder: '请输入批次号',
      },
    )
  ).value.trim()
  const lot = releasedLots.value.find((item) => item.lot_no === lotNo)
  if (!lot) {
    ElMessage.error('未找到该已放行批次')
    return
  }
  const evaluation = await lotApi.evaluateCertificate(lot.id)
  if (!evaluation.data.eligible) {
    ElMessage.warning(evaluation.data.reasons.join('；'))
    return
  }
  issuing.value = true
  try {
    const issued = await lotApi.issueCertificate(lot.id)
    ElMessage.success(`合格证已签发：${issued.data.cert_no}`)
    await load()
  } finally {
    issuing.value = false
  }
}

onMounted(load)
</script>

<template>
  <div class="page-shell">
    <PageHeader
      eyebrow="检测与证照"
      title="检测与合格证"
      description="检测结果作为放行和开证证据；合格证状态独立于批次生命周期。"
    >
      <el-button :icon="Refresh" :loading="loading" @click="load">刷新</el-button>
    </PageHeader>

    <el-tabs v-model="activeTab">
      <el-tab-pane :label="`检测记录 ${tests.length}`" name="tests">
        <section class="surface">
          <div class="surface-head">
            <div>
              <h2 class="surface-title">检测记录</h2>
              <p class="surface-subtitle">不合格或未确认结果会阻断放行</p>
            </div>
            <el-button v-if="canTest" type="primary" :icon="Plus" @click="openTest">
              进入检测报告
            </el-button>
          </div>
          <el-table v-loading="loading" :data="tests" size="large">
            <el-table-column label="批次" min-width="170">
              <template #default="{ row }">
                <button class="record-main record-link" type="button" @click="router.push(`/lots/${row.lot_id}`)">
                  <b>{{ row.lot_no }}</b><span>{{ row.crop_name }}</span>
                </button>
              </template>
            </el-table-column>
            <el-table-column label="检测项目" min-width="150" prop="item" />
            <el-table-column label="结果 / 限量" width="150">
              <template #default="{ row }">{{ row.result ?? '—' }} / {{ row.limit_value ?? '—' }} {{ row.unit || '' }}</template>
            </el-table-column>
            <el-table-column label="结论" width="100">
              <template #default="{ row }">
                <StatusBadge :status="row.passed ? 'allowed' : 'blocked'" :label="row.passed ? '合格' : '不合格'" />
              </template>
            </el-table-column>
            <el-table-column label="报告号" width="160" prop="report_no" />
            <el-table-column label="检测日期" width="120">
              <template #default="{ row }">{{ formatDate(row.tested_at) }}</template>
            </el-table-column>
          </el-table>
          <div v-if="!tests.length" class="empty-hint">暂无检测记录。</div>
        </section>
      </el-tab-pane>

      <el-tab-pane :label="`合格证 ${certificates.length}`" name="certificates">
        <section class="surface">
          <div class="surface-head">
            <div>
              <h2 class="surface-title">合格证记录</h2>
              <p class="surface-subtitle">签发时固定核查运行与放行签字证据</p>
            </div>
            <el-button v-if="canIssue" type="primary" :icon="Plus" :loading="issuing" @click="issueCertificate">签发合格证</el-button>
          </div>
          <el-table v-loading="loading" :data="certificates" size="large">
            <el-table-column label="合格证号" min-width="190">
              <template #default="{ row }"><code class="cert-no">{{ row.cert_no }}</code></template>
            </el-table-column>
            <el-table-column label="批次" min-width="170">
              <template #default="{ row }">
                <button class="record-main record-link" type="button" @click="router.push(`/lots/${row.lot_id}`)">
                  <b>{{ row.lot_no }}</b><span>{{ row.crop_name }}</span>
                </button>
              </template>
            </el-table-column>
            <el-table-column label="状态" width="110">
              <template #default="{ row }"><StatusBadge :status="row.status === 'issued' ? 'completed' : 'cancelled'" :label="row.status === 'issued' ? '已签发' : row.status" /></template>
            </el-table-column>
            <el-table-column label="出库进度" min-width="170">
              <template #default="{ row }">
                <div class="ship-cell">
                  <b class="tabular">
                    {{ row.shipped_quantity ?? '0.00' }} / {{ row.quantity ?? '—' }}
                    <span class="muted">{{ row.quantity_unit }}</span>
                  </b>
                  <span :class="{ 'text-danger': row.remaining_quantity != null && Number(row.remaining_quantity) <= 0 }">
                    {{
                      row.remaining_quantity == null
                        ? '证书未载明数量'
                        : Number(row.remaining_quantity) > 0
                          ? `剩余 ${row.remaining_quantity}`
                          : '已全部出库'
                    }}
                  </span>
                </div>
              </template>
            </el-table-column>
            <el-table-column label="签发人" width="130" prop="issuer" />
            <el-table-column label="签发时间" width="170">
              <template #default="{ row }">{{ formatDate(row.issued_at, true) }}</template>
            </el-table-column>
          </el-table>
          <div v-if="!certificates.length" class="empty-hint">暂无合格证记录。</div>
        </section>
      </el-tab-pane>
    </el-tabs>

  </div>
</template>

<style scoped>
.record-main {
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.record-link {
  padding: 0;
  border: 0;
  text-align: left;
  background: transparent;
  cursor: pointer;
}

.record-main b {
  color: #304238;
  font-size: 12px;
}

.record-main span {
  color: #8d9791;
  font-size: 9px;
}

.cert-no {
  padding: 4px 7px;
  border-radius: 6px;
  color: var(--brand);
  background: #edf5f0;
  font-size: 10px;
}

.ship-cell {
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.ship-cell b {
  color: #304238;
  font-size: 12px;
  font-weight: 640;
}

.ship-cell span {
  color: #8d9791;
  font-size: 11px;
}

.ship-cell .text-danger {
  color: var(--brand);
  font-weight: 620;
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

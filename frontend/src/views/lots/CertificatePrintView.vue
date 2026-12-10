<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { ArrowLeft, Printer } from '@element-plus/icons-vue'
import QRCode from 'qrcode'
import { lotApi } from '@/api'
import type { LotCertificate, LotWorkbench } from '@/types'
import { formatDate } from '@/utils/format'

const route = useRoute()
const router = useRouter()
const loading = ref(false)
const workbench = ref<LotWorkbench | null>(null)
const qrDataUrl = ref('')

const lot = computed(() => workbench.value?.lot || null)
const certificate = computed<LotCertificate | null>(
  () => workbench.value?.certificates.find((item) => item.status === 'issued') || null,
)
const snapshot = computed(() => certificate.value?.snapshot_json || {})

const verifyUrl = computed(() => {
  const code = certificate.value?.verify_code
  if (!code) return ''
  const base = import.meta.env.VITE_PUBLIC_BASE_URL || window.location.origin
  return `${base.replace(/\/$/, '')}/verify/${code}`
})

const testText = computed(() => {
  const summary = snapshot.value.test_summary
  if (!summary || !summary.count) return '未登记检测记录'
  const items = (summary.items || []).join('、') || '农药残留'
  return `${items} ${summary.count} 项，结论：${summary.passed ? '合格' : '不合格'}`
})

const declineText = computed(() => snapshot.value.declaration || '')
const isLegacy = computed(() => Boolean(snapshot.value.legacy || snapshot.value.backfilled))

async function load() {
  loading.value = true
  try {
    const id = Number(route.params.id)
    const { data } = await lotApi.workbench(id)
    workbench.value = data
    if (verifyUrl.value) {
      qrDataUrl.value = await QRCode.toDataURL(verifyUrl.value, {
        width: 320,
        margin: 1,
        errorCorrectionLevel: 'M',
      })
    }
  } catch {
    ElMessage.error('加载合格证失败')
  } finally {
    loading.value = false
  }
}

function print() {
  window.print()
}

onMounted(load)
</script>

<template>
  <div v-loading="loading" class="cert-page">
    <div class="cert-actions">
      <el-button :icon="ArrowLeft" @click="router.back()">返回批次</el-button>
      <el-button v-if="certificate" type="primary" :icon="Printer" @click="print">
        打印合格证
      </el-button>
    </div>

    <div v-if="!certificate" class="cert-empty">
      <p>该批次尚未签发合格证。</p>
      <el-button @click="router.push(`/lots/${route.params.id}`)">回到批次详情</el-button>
    </div>

    <div v-else class="cert-sheet">
      <div class="cert-title">食用农产品承诺达标合格证</div>
      <div class="cert-subtitle">Certificate of Compliance for Edible Agricultural Products</div>

      <div class="cert-body">
        <table class="cert-table">
          <tbody>
            <tr>
              <th>承诺主体</th>
              <td>{{ snapshot.issuer_org || '—' }}</td>
            </tr>
            <tr>
              <th>产地</th>
              <td>{{ snapshot.origin_place || '—' }}</td>
            </tr>
            <tr>
              <th>产品名称</th>
              <td>
                {{ snapshot.product_name || '—' }}
                <span v-if="snapshot.variety" class="muted">（{{ snapshot.variety }}）</span>
              </td>
            </tr>
            <tr>
              <th>数量</th>
              <td class="strong">
                {{ snapshot.quantity ? `${snapshot.quantity} ${snapshot.quantity_unit || ''}` : '—' }}
              </td>
            </tr>
            <tr>
              <th>采收日期</th>
              <td>{{ snapshot.harvest_date || '—' }}</td>
            </tr>
            <tr>
              <th>检测情况</th>
              <td>{{ testText }}</td>
            </tr>
            <tr>
              <th>生产地块</th>
              <td>{{ snapshot.plot_name || snapshot.plot_code || '—' }}</td>
            </tr>
            <tr>
              <th>联系方式</th>
              <td>
                {{ snapshot.contact_name || '—' }}
                <span v-if="snapshot.contact_phone" class="muted">
                  {{ snapshot.contact_phone }}
                </span>
              </td>
            </tr>
          </tbody>
        </table>

        <div class="cert-qr">
          <img v-if="qrDataUrl" :src="qrDataUrl" alt="合格证二维码" />
          <div class="qr-caption">扫码验真</div>
          <div class="qr-code">{{ certificate.verify_code || '—' }}</div>
        </div>
      </div>

      <div class="cert-declaration">
        <b>承诺声明：</b>{{ declineText }}
      </div>

      <div class="cert-footer">
        <div>
          <span>证号：</span>{{ certificate.cert_no }}
        </div>
        <div>
          <span>开具人：</span>{{ certificate.issuer || '—' }}
        </div>
        <div>
          <span>开具日期：</span>
          {{ certificate.issued_at ? formatDate(certificate.issued_at) : '—' }}
        </div>
      </div>

      <div v-if="isLegacy" class="cert-legacy">
        提示：该证书由历史数据补录生成，证面要素可能与开证时点的实际情况存在差异。
      </div>
    </div>

    <div v-if="certificate" class="cert-hint">
      二维码指向公开查询页 <code>{{ verifyUrl }}</code>。
      本地演示时手机无法访问 127.0.0.1，可用同一台电脑的浏览器打开该地址验证。
      部署后用 <code>VITE_PUBLIC_BASE_URL</code> 配置成公网地址即可扫码。
    </div>
  </div>
</template>

<style scoped>
.cert-page {
  max-width: 880px;
  margin: 0 auto;
  padding: 20px 16px 40px;
}

.cert-actions {
  display: flex;
  justify-content: space-between;
  margin-bottom: 16px;
}

.cert-empty {
  padding: 60px;
  text-align: center;
  color: #909399;
  background: #fff;
  border-radius: 12px;
  border: 1px solid #e4e7ed;
}

.cert-sheet {
  background: #fff;
  border: 1px solid #e4e7ed;
  border-radius: 12px;
  padding: 32px 36px;
  box-shadow: 0 2px 12px rgba(0, 0, 0, 0.04);
}

.cert-title {
  text-align: center;
  font-size: 24px;
  font-weight: 500;
  letter-spacing: 2px;
  color: #2f3a2c;
}

.cert-subtitle {
  text-align: center;
  font-size: 11px;
  color: #b0b4a8;
  letter-spacing: 0.5px;
  margin: 6px 0 20px;
}

.cert-body {
  display: flex;
  gap: 24px;
  align-items: flex-start;
}

.cert-table {
  flex: 1;
  border-collapse: collapse;
  font-size: 13px;
}

.cert-table th,
.cert-table td {
  border: 1px solid #dfe4d8;
  padding: 9px 12px;
  text-align: left;
  vertical-align: middle;
}

.cert-table th {
  width: 108px;
  background: #f4f7f0;
  color: #4a5544;
  font-weight: 500;
}

.cert-table td {
  color: #2f3a2c;
}

.cert-table .strong {
  font-weight: 500;
  color: #3b6d11;
}

.muted {
  color: #909399;
  margin-left: 4px;
}

.cert-qr {
  width: 148px;
  text-align: center;
  flex-shrink: 0;
}

.cert-qr img {
  width: 148px;
  height: 148px;
  border: 1px solid #e4e7ed;
  border-radius: 8px;
}

.qr-caption {
  font-size: 12px;
  color: #7aa874;
  margin-top: 6px;
}

.qr-code {
  font-size: 11px;
  color: #b0b4a8;
  font-family: var(--font-mono, monospace);
  letter-spacing: 0.5px;
  word-break: break-all;
}

.cert-declaration {
  margin-top: 20px;
  padding: 12px 14px;
  background: #f7faf4;
  border-left: 3px solid #97c459;
  border-radius: 4px;
  font-size: 12px;
  line-height: 1.9;
  color: #4a5544;
}

.cert-footer {
  display: flex;
  justify-content: space-between;
  gap: 16px;
  margin-top: 18px;
  font-size: 12px;
  color: #5f5e5a;
}

.cert-footer span {
  color: #909399;
}

.cert-legacy {
  margin-top: 14px;
  font-size: 11px;
  color: #b88230;
  background: #fdf6ec;
  padding: 8px 10px;
  border-radius: 4px;
}

.cert-hint {
  margin-top: 14px;
  font-size: 12px;
  color: #909399;
  line-height: 1.8;
}

.cert-hint code {
  background: #f2f3f5;
  padding: 1px 5px;
  border-radius: 3px;
  font-size: 11px;
}

@media print {
  .cert-actions,
  .cert-hint {
    display: none !important;
  }

  .cert-page {
    padding: 0;
    max-width: none;
  }

  .cert-sheet {
    border: none;
    box-shadow: none;
    padding: 0;
  }
}

@page {
  size: A4;
  margin: 18mm;
}
</style>

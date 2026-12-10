<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { publicApi } from '@/api'
import type { PublicCertificate } from '@/types'

const route = useRoute()
const loading = ref(true)
const certificate = ref<PublicCertificate | null>(null)
const notFound = ref(false)

const badgeClass = computed(() => (certificate.value?.available ? 'ok' : 'void'))
const badgeText = computed(() => {
  const cert = certificate.value
  if (!cert) return ''
  if (cert.available) return '证书真实有效'
  if (cert.status !== 'issued') return '证书已作废'
  return '证书暂不可用'
})

function formatDate(value: string | null) {
  if (!value) return '—'
  return value.slice(0, 10)
}

onMounted(async () => {
  const code = String(route.params.code || '')
  if (!code) {
    notFound.value = true
    loading.value = false
    return
  }
  try {
    const { data } = await publicApi.verifyCertificate(code)
    certificate.value = data
  } catch {
    notFound.value = true
  } finally {
    loading.value = false
  }
})
</script>

<template>
  <div class="verify-page">
    <div class="verify-card">
      <div class="verify-brand">
        <div class="brand-mark">证</div>
        <div>
          <h1>合格证查询</h1>
          <p>食用农产品承诺达标合格证 · 扫码验真</p>
        </div>
      </div>

      <div v-if="loading" class="verify-state">正在核验证书…</div>

      <div v-else-if="notFound" class="verify-state">
        <div class="state-icon state-icon--warn">!</div>
        <h2>未查询到该合格证</h2>
        <p>证书编号可能输入有误，或该证书尚未签发。请核对后重试。</p>
      </div>

      <div v-else-if="certificate" class="verify-body">
        <div class="verify-badge" :class="badgeClass">
          <span class="badge-dot"></span>
          {{ badgeText }}
        </div>

        <div v-if="certificate.notice" class="verify-notice">{{ certificate.notice }}</div>

        <dl class="verify-list">
          <div><dt>证书编号</dt><dd class="mono">{{ certificate.cert_no }}</dd></div>
          <div><dt>承诺主体</dt><dd>{{ certificate.issuer_org || '—' }}</dd></div>
          <div><dt>产地</dt><dd>{{ certificate.origin_place || '—' }}</dd></div>
          <div>
            <dt>产品名称</dt>
            <dd>
              {{ certificate.product_name || '—' }}
              <span v-if="certificate.variety" class="muted">（{{ certificate.variety }}）</span>
            </dd>
          </div>
          <div>
            <dt>数量</dt>
            <dd class="strong">
              {{ certificate.quantity ? `${certificate.quantity} ${certificate.quantity_unit || ''}` : '—' }}
            </dd>
          </div>
          <div><dt>采收日期</dt><dd>{{ formatDate(certificate.harvest_date) }}</dd></div>
          <div>
            <dt>检测情况</dt>
            <dd :class="certificate.test_passed ? 'pass' : 'fail'">
              <template v-if="certificate.tested">
                {{ certificate.test_items.join('、') || '农药残留' }}
                {{ certificate.test_count }} 项 ·
                {{ certificate.test_passed ? '合格' : '不合格' }}
              </template>
              <template v-else>未登记检测记录</template>
            </dd>
          </div>
          <div>
            <dt>生产者</dt>
            <dd>
              {{ certificate.contact_name || '—' }}
              <span v-if="certificate.contact_phone" class="muted">
                {{ certificate.contact_phone }}
              </span>
            </dd>
          </div>
          <div><dt>开具日期</dt><dd>{{ formatDate(certificate.issued_at) }}</dd></div>
        </dl>

        <div v-if="certificate.declaration" class="verify-declaration">
          {{ certificate.declaration }}
        </div>

        <div class="verify-foot">
          本页数据由生产主体业务系统实时提供，仅用于核验证书真伪。
        </div>
      </div>
    </div>

    <div class="verify-tip">证书编号：{{ route.params.code }}</div>
  </div>
</template>

<style scoped>
.verify-page {
  min-height: 100vh;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: 32px 16px;
  background: #f5f7f2;
}

.verify-card {
  width: 100%;
  max-width: 480px;
  background: #fff;
  border-radius: 16px;
  border: 1px solid #e4e7ed;
  padding: 28px 26px;
  box-shadow: 0 4px 20px rgba(60, 80, 50, 0.06);
}

.verify-brand {
  display: flex;
  align-items: center;
  gap: 12px;
  padding-bottom: 18px;
  border-bottom: 1px solid #eef0ea;
}

.brand-mark {
  width: 42px;
  height: 42px;
  border-radius: 10px;
  background: #eaf3de;
  color: #3b6d11;
  font-size: 20px;
  font-weight: 500;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

.verify-brand h1 {
  margin: 0;
  font-size: 16px;
  font-weight: 500;
  color: #2f3a2c;
}

.verify-brand p {
  margin: 3px 0 0;
  font-size: 12px;
  color: #909399;
}

.verify-state {
  padding: 40px 8px;
  text-align: center;
  color: #909399;
  font-size: 13px;
}

.verify-state h2 {
  margin: 14px 0 8px;
  font-size: 15px;
  font-weight: 500;
  color: #2f3a2c;
}

.verify-state p {
  margin: 0;
  font-size: 12px;
  line-height: 1.8;
}

.state-icon {
  width: 44px;
  height: 44px;
  margin: 0 auto;
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 22px;
  font-weight: 500;
}

.state-icon--warn {
  background: #fdf6ec;
  color: #b88230;
}

.verify-badge {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  margin: 18px 0 16px;
  padding: 7px 14px;
  border-radius: 20px;
  font-size: 13px;
  font-weight: 500;
}

.verify-badge.ok {
  background: #eaf3de;
  color: #3b6d11;
}

.verify-badge.void {
  background: #fcebeb;
  color: #a32d2d;
}

.verify-notice {
  margin: -6px 0 16px;
  padding: 10px 12px;
  border-left: 3px solid #e24b4a;
  border-radius: 6px;
  background: #fcebeb;
  color: #79201f;
  font-size: 12px;
  line-height: 1.7;
}

.badge-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: currentColor;
}

.verify-list {
  margin: 0;
}

.verify-list > div {
  display: flex;
  gap: 12px;
  padding: 10px 0;
  border-bottom: 1px dashed #eef0ea;
  font-size: 13px;
}

.verify-list > div:last-child {
  border-bottom: none;
}

.verify-list dt {
  width: 76px;
  flex-shrink: 0;
  color: #909399;
  font-size: 12px;
  line-height: 1.6;
}

.verify-list dd {
  margin: 0;
  color: #2f3a2c;
  line-height: 1.6;
  flex: 1;
}

.verify-list dd.strong {
  font-weight: 500;
  color: #3b6d11;
}

.verify-list dd.pass {
  color: #3b6d11;
}

.verify-list dd.fail {
  color: #a32d2d;
}

.verify-list dd.mono {
  font-family: var(--font-mono, monospace);
  font-size: 12px;
  letter-spacing: 0.4px;
}

.muted {
  color: #909399;
  margin-left: 4px;
}

.verify-declaration {
  margin-top: 16px;
  padding: 11px 13px;
  background: #f7faf4;
  border-left: 3px solid #97c459;
  border-radius: 4px;
  font-size: 12px;
  line-height: 1.9;
  color: #4a5544;
}

.verify-foot {
  margin-top: 16px;
  font-size: 11px;
  color: #b0b4a8;
  text-align: center;
}

.verify-tip {
  margin-top: 16px;
  font-size: 11px;
  color: #b0b4a8;
  font-family: var(--font-mono, monospace);
}
</style>

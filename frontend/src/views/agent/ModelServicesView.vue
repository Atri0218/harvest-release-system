<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  CircleCheck,
  Connection,
  Cpu,
  Delete,
  Edit,
  Key,
  Plus,
  Refresh,
  VideoPlay,
} from '@element-plus/icons-vue'
import { agentApi, dashboardApi } from '@/api'
import PageHeader from '@/components/PageHeader.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { useAuthStore } from '@/stores/auth'
import type { ModelService } from '@/types'

const props = withDefaults(defineProps<{ embedded?: boolean }>(), {
  embedded: false,
})
const auth = useAuthStore()
const loading = ref(false)
const models = ref<ModelService[]>([])
const health = ref<Record<string, any> | null>(null)
const testingId = ref<number | null>(null)
const dialogVisible = ref(false)
const editing = ref<ModelService | null>(null)
const saving = ref(false)
const form = reactive({
  provider: 'dashscope',
  display_name: '通义千问',
  model_name: 'qwen3.8-flash',
  base_url: 'https://dashscope.aliyuncs.com/compatible-mode/v1',
  api_key_env: 'DASHSCOPE_API_KEY',
  enabled: true,
  is_default: false,
})
const canManage = computed(() => auth.user?.role === 'admin')

async function load() {
  loading.value = true
  try {
    const [modelResult, healthResult] = await Promise.all([
      agentApi.models(),
      dashboardApi.health().catch(() => null),
    ])
    models.value = modelResult.data
    health.value = healthResult?.data || null
  } finally {
    loading.value = false
  }
}

async function test(row: ModelService) {
  testingId.value = row.id
  try {
    const { data } = await agentApi.testModel(row.id)
    ElMessage.success(`${data.message} · ${data.latency_ms} ms`)
  } finally {
    testingId.value = null
  }
}

function openCreate() {
  editing.value = null
  Object.assign(form, {
    provider: 'dashscope',
    display_name: '通义千问',
    model_name: 'qwen3.8-flash',
    base_url: 'https://dashscope.aliyuncs.com/compatible-mode/v1',
    api_key_env: 'DASHSCOPE_API_KEY',
    enabled: true,
    is_default: false,
  })
  dialogVisible.value = true
}

function openEdit(row: ModelService) {
  editing.value = row
  Object.assign(form, {
    provider: row.provider,
    display_name: row.display_name,
    model_name: row.model_name,
    base_url: row.base_url,
    api_key_env: row.api_key_env,
    enabled: Boolean(row.enabled),
    is_default: Boolean(row.is_default),
  })
  dialogVisible.value = true
}

async function submit() {
  saving.value = true
  try {
    if (editing.value) {
      await agentApi.updateModel(editing.value.id, form)
    } else {
      await agentApi.createModel(form)
    }
    ElMessage.success(editing.value ? '模型服务已更新' : '模型服务已新增')
    dialogVisible.value = false
    await load()
  } finally {
    saving.value = false
  }
}

async function disable(row: ModelService) {
  await ElMessageBox.confirm(`确认停用模型服务“${row.display_name}”？`, '停用模型服务', {
    type: 'warning',
    confirmButtonText: '停用',
    cancelButtonText: '取消',
  })
  await agentApi.disableModel(row.id)
  ElMessage.success('模型服务已停用')
  await load()
}

onMounted(load)

defineExpose({ load, openCreate })
</script>

<template>
  <div v-loading="loading" class="page-shell">
    <PageHeader
      v-if="!props.embedded"
      eyebrow="MODEL PROVIDER"
      title="模型服务管理"
      description="统一查看问答生成与本地向量服务。密钥仅从后端环境变量读取，页面不会展示原文。"
    >
      <el-button :icon="Refresh" @click="load">刷新</el-button>
      <el-button v-if="canManage" type="primary" :icon="Plus" @click="openCreate">新增服务</el-button>
    </PageHeader>

    <section class="service-summary">
      <div class="service-summary__mark"><Connection /></div>
      <div>
        <b>模型调用与业务数据分离</b>
        <p>Qwen 负责 RAG 回答和 Agent 工具选择；bge-m3 仅负责本地 Embedding。</p>
      </div>
      <span class="environment-tag">环境变量密钥</span>
    </section>

    <section class="model-grid">
      <article v-for="model in models" :key="model.id" class="surface model-card">
        <div class="model-card__head">
          <span class="provider-mark"><Cpu /></span>
          <StatusBadge
            :status="model.key_configured ? 'completed' : 'failed'"
            :label="model.key_configured ? '密钥已配置' : '密钥未配置'"
          />
        </div>
        <h2>{{ model.display_name }}</h2>
        <p class="model-name">{{ model.model_name }}</p>
        <dl>
          <div>
            <dt>服务商</dt>
            <dd>{{ model.provider }}</dd>
          </div>
          <div>
            <dt>接口地址</dt>
            <dd>{{ model.base_url }}</dd>
          </div>
          <div>
            <dt>密钥变量</dt>
            <dd><Key style="width: 12px" /> {{ model.api_key_env }}</dd>
          </div>
          <div>
            <dt>默认服务</dt>
            <dd>{{ model.is_default ? '是' : '否' }}</dd>
          </div>
        </dl>
        <div class="card-actions">
          <el-button
            v-if="canManage"
            :icon="VideoPlay"
            :loading="testingId === model.id"
            @click="test(model)"
          >测试连接</el-button>
          <el-button v-if="canManage" :icon="Edit" @click="openEdit(model)">编辑</el-button>
          <el-button v-if="canManage" link type="danger" :icon="Delete" @click="disable(model)">停用</el-button>
        </div>
      </article>

      <article class="surface model-card local-card">
        <div class="model-card__head">
          <span class="provider-mark local"><Connection /></span>
          <StatusBadge
            :status="health?.components?.ollama?.ok ? 'completed' : 'failed'"
            :label="health?.components?.ollama?.ok ? '服务在线' : '服务离线'"
          />
        </div>
        <h2>本地向量服务</h2>
        <p class="model-name">Ollama · bge-m3</p>
        <dl>
          <div>
            <dt>接口地址</dt>
            <dd>{{ health?.components?.ollama?.base_url || 'http://127.0.0.1:11434' }}</dd>
          </div>
          <div>
            <dt>向量维度</dt>
            <dd>1024</dd>
          </div>
          <div>
            <dt>本地对话模型</dt>
            <dd>qwen3.5:2b</dd>
          </div>
          <div>
            <dt>使用范围</dt>
            <dd>文档与查询向量化</dd>
          </div>
        </dl>
        <div class="local-state">
          <CircleCheck v-if="health?.components?.ollama?.ok" />
          <span>{{ health?.components?.ollama?.ok ? 'Ollama 网络连接正常' : '请确认 Ollama 已启动' }}</span>
        </div>
      </article>
    </section>

    <div class="security-panel">
      <div>
        <h3>密钥安全边界</h3>
        <p>
          API Key 不进入前端、数据库明文或 Agent State。后端只保存环境变量名，调用时从当前进程环境读取。
        </p>
      </div>
      <code>CHAT_API_KEY_ENV=DASHSCOPE_API_KEY</code>
    </div>

    <el-dialog v-model="dialogVisible" :title="editing ? '编辑模型服务' : '新增模型服务'" width="560px">
      <el-form label-position="top">
        <div class="form-grid">
          <el-form-item label="服务商"><el-input v-model="form.provider" /></el-form-item>
          <el-form-item label="显示名称"><el-input v-model="form.display_name" /></el-form-item>
          <el-form-item label="模型名称"><el-input v-model="form.model_name" /></el-form-item>
          <el-form-item label="密钥环境变量"><el-input v-model="form.api_key_env" /></el-form-item>
        </div>
        <el-form-item label="兼容接口地址"><el-input v-model="form.base_url" /></el-form-item>
        <div class="form-grid">
          <el-form-item label="启用"><el-switch v-model="form.enabled" /></el-form-item>
          <el-form-item label="设为默认"><el-switch v-model="form.is_default" /></el-form-item>
        </div>
      </el-form>
      <div class="dialog-note">页面只保存环境变量名，API Key 原文仍由后端进程环境提供。</div>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="submit">保存服务</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.service-summary {
  display: flex;
  align-items: center;
  gap: 14px;
  padding: 16px 18px;
  border: 1px solid #dfe9e3;
  border-radius: 13px;
  background: #f4f9f6;
}

.service-summary__mark {
  display: grid;
  width: 36px;
  height: 36px;
  flex: 0 0 auto;
  place-items: center;
  border-radius: 10px;
  color: var(--brand);
  background: #e3f0e9;
}

.service-summary__mark :deep(svg) {
  width: 18px;
}

.service-summary > div:nth-child(2) {
  flex: 1;
}

.service-summary b {
  color: #2e463a;
  font-size: 12px;
}

.service-summary p {
  margin: 4px 0 0;
  color: #728077;
  font-size: 11px;
}

.environment-tag {
  padding: 4px 8px;
  border-radius: 999px;
  color: #5e7668;
  background: #fff;
  font-size: 9px;
}

.model-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
}

.model-card {
  padding: 21px;
}

.model-card__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.provider-mark {
  display: grid;
  width: 38px;
  height: 38px;
  place-items: center;
  border-radius: 11px;
  color: var(--brand);
  background: var(--brand-soft);
}

.provider-mark :deep(svg) {
  width: 18px;
}

.provider-mark.local {
  color: #99682f;
  background: #fbf1e4;
}

.model-card h2 {
  margin: 18px 0 3px;
  color: #283b31;
  font-size: 18px;
}

.model-name {
  margin: 0;
  color: var(--brand);
  font-family: "Cascadia Code", Consolas, monospace;
  font-size: 11px;
}

dl {
  display: grid;
  gap: 11px;
  margin: 20px 0;
  padding: 15px 0;
  border-block: 1px solid #eef2ef;
}

dl div {
  display: grid;
  grid-template-columns: 88px minmax(0, 1fr);
  gap: 10px;
}

dt {
  color: #929b96;
  font-size: 10px;
}

dd {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: 5px;
  margin: 0;
  overflow-wrap: anywhere;
  color: #56655d;
  font-size: 10px;
}

.card-actions {
  display: flex;
  align-items: center;
  gap: 6px;
}

.card-actions .el-button {
  flex: 1;
}

.local-state {
  display: flex;
  align-items: center;
  gap: 7px;
  color: #5c7466;
  font-size: 10px;
}

.local-state :deep(svg) {
  width: 14px;
  color: #4e936d;
}

.security-panel {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 24px;
  padding: 18px 20px;
  border: 1px solid var(--line);
  border-radius: 13px;
  background: #fff;
}

.security-panel h3 {
  margin: 0 0 5px;
  color: #33463b;
  font-size: 13px;
}

.security-panel p {
  margin: 0;
  color: #818c85;
  font-size: 10px;
  line-height: 1.7;
}

.security-panel code {
  flex: 0 0 auto;
  padding: 7px 9px;
  border-radius: 7px;
  color: #68786f;
  background: #f4f6f4;
  font-size: 9px;
}

.form-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0 14px;
}

.dialog-note {
  margin-top: 10px;
  padding: 10px 12px;
  border-radius: 8px;
  color: #77857d;
  background: #f5f8f6;
  font-size: 10px;
}

@media (max-width: 860px) {
  .model-grid {
    grid-template-columns: 1fr;
  }

  .security-panel {
    align-items: flex-start;
    flex-direction: column;
  }

  .form-grid {
    grid-template-columns: 1fr;
  }
}
</style>

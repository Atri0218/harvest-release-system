<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { ArrowRight, Refresh, Setting } from '@element-plus/icons-vue'
import { agentApi } from '@/api'
import { agentPlatformApi, type AgentDef } from '@/api/agentPlatform'
import PageHeader from '@/components/PageHeader.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import type { AgentConfig, ModelService } from '@/types'

const props = withDefaults(defineProps<{ embedded?: boolean }>(), {
  embedded: false,
})
const loading = ref(false)
const saving = ref(false)
const agents = ref<AgentDef[]>([])
const configs = ref<AgentConfig[]>([])
const models = ref<ModelService[]>([])
const selectedKey = ref('')
const form = reactive({
  name: '',
  system_prompt: '',
  model_service_id: null as number | null,
  temperature: 0.2,
  retrieval_enabled: false,
  max_steps: 6,
  timeout_seconds: 30,
  enabled_tools: [] as string[],
  enabled: true,
})

const flowMap: Record<string, Array<{ title: string; description: string }>> = {
  harvest: [
    { title: '接收预测任务', description: '读取作物、时间范围和当前用户数据权限' },
    { title: '规则计算窗口', description: '成熟周期与安全间隔期取更晚日期' },
    { title: '查询采收候选', description: '调用候选工具并标明证据缺口' },
    { title: '人工确认', description: '生产统计员确认地块、计划日和数量' },
    { title: '创建批次草稿', description: '只创建 planned 批次，不自动放行' },
  ],
  weather: [
    { title: '获取天气数据', description: '查询默认地点未来 1～14 天逐日预报' },
    { title: '识别风险', description: '规则判断降雨、大风、高温和低温风险' },
    { title: '区分场景', description: '分别说明大棚与露地的农事影响' },
    { title: '给出窗口建议', description: '提示施药、采收和运输注意事项' },
    { title: '人工决策', description: '天气 Agent 不直接修改采收计划或放行批次' },
  ],
  steward: [
    { title: 'Router', description: '判断现场代录、阻断清单或客户索证 Skill' },
    { title: '选择 Skill', description: '只向模型暴露该领域工具集' },
    { title: 'Skill 执行', description: '代录用药、下载阻断清单或生成追溯案卷' },
    { title: '结果确认', description: '写入和任务必须人工确认，下载文件带权限边界' },
  ],
}

const selectedAgent = computed(
  () => agents.value.find((item) => item.key === selectedKey.value) || null,
)
const selectedConfig = computed(
  () => configs.value.find((item) => item.agent_key === selectedKey.value) || null,
)
const selectedFlow = computed(() => flowMap[selectedKey.value] || [])

async function load() {
  loading.value = true
  try {
    const [catalogResult, configResult, modelResult] = await Promise.all([
      agentPlatformApi.catalog(),
      agentApi.agentConfigs(),
      agentApi.models(),
    ])
    agents.value = catalogResult.data
    configs.value = configResult.data
    models.value = modelResult.data
    const first =
      selectedKey.value ||
      agents.value[0]?.key ||
      ''
    selectAgent(first)
  } finally {
    loading.value = false
  }
}

function selectAgent(key: string) {
  const config = configs.value.find((item) => item.agent_key === key)
  if (!config) return
  selectedKey.value = key
  Object.assign(form, {
    name: config.name,
    system_prompt: config.system_prompt,
    model_service_id: config.model_service_id,
    temperature: Number(config.temperature),
    retrieval_enabled: Boolean(config.retrieval_enabled),
    max_steps: config.max_steps,
    timeout_seconds: config.timeout_seconds,
    enabled_tools: [...config.enabled_tools],
    enabled: Boolean(config.enabled),
  })
}

async function save() {
  if (!selectedKey.value) return
  saving.value = true
  try {
    await agentApi.saveAgentConfig(selectedKey.value, form)
    ElMessage.success('智能体编排已保存，下次运行立即生效')
    await load()
  } finally {
    saving.value = false
  }
}

onMounted(load)
defineExpose({ load, save })
</script>

<template>
  <div v-loading="loading" class="page-shell">
    <PageHeader
      v-if="!props.embedded"
      eyebrow="AGENT ORCHESTRATION"
      title="智能体编排"
      description="左侧选择具体 Agent，右侧配置步骤链、模型、知识检索、工具权限与系统提示词。"
    >
      <el-button :icon="Refresh" @click="load">重置</el-button>
      <el-button type="primary" :loading="saving" @click="save">保存编排</el-button>
    </PageHeader>

    <section class="orchestration">
      <aside class="agent-list">
        <button
          v-for="agent in agents"
          :key="agent.key"
          type="button"
          class="agent-list__item"
          :class="{ 'is-active': selectedKey === agent.key }"
          @click="selectAgent(agent.key)"
        >
          <span class="agent-arch">{{ agent.architecture }}</span>
          <b>{{ agent.name }}</b>
          <small>{{ agent.summary }}</small>
        </button>
      </aside>

      <div v-if="selectedAgent && selectedConfig" class="editor">
        <header class="editor-head">
          <div>
            <div class="editor-title">
              <h2>{{ selectedAgent.name }}</h2>
              <el-tag effect="plain">{{ selectedAgent.architecture }}</el-tag>
            </div>
            <p>{{ selectedAgent.architecture_note }}</p>
          </div>
          <div class="editor-actions">
            <StatusBadge
              :status="form.enabled ? 'completed' : 'cancelled'"
              :label="form.enabled ? '已启用' : '已停用'"
            />
            <el-button type="primary" :loading="saving" @click="save">保存编排</el-button>
          </div>
        </header>

        <div class="flow-strip">
          <template v-for="(step, index) in selectedFlow" :key="step.title">
            <article class="flow-node">
              <span>STEP {{ String(index + 1).padStart(2, '0') }}</span>
              <b>{{ step.title }}</b>
              <small>{{ step.description }}</small>
            </article>
            <el-icon v-if="index < selectedFlow.length - 1" class="flow-arrow">
              <ArrowRight />
            </el-icon>
          </template>
        </div>

        <el-form label-position="top" class="config-form">
          <div class="form-grid">
            <el-form-item label="智能体名称">
              <el-input v-model="form.name" maxlength="100" />
            </el-form-item>
            <el-form-item label="指定模型服务">
              <el-select v-model="form.model_service_id" clearable style="width: 100%">
                <el-option
                  v-for="model in models"
                  :key="model.id"
                  :label="`${model.display_name} · ${model.model_name}`"
                  :value="model.id"
                  :disabled="!model.enabled"
                />
              </el-select>
            </el-form-item>
          </div>

          <div class="form-grid form-grid--three">
            <el-form-item label="模型温度">
              <div class="slider-field">
                <el-slider v-model="form.temperature" :min="0" :max="1" :step="0.05" />
                <span>{{ form.temperature.toFixed(2) }}</span>
              </div>
            </el-form-item>
            <el-form-item label="知识检索">
              <el-switch
                v-model="form.retrieval_enabled"
                active-text="允许 RAG"
                inactive-text="禁用 RAG"
              />
            </el-form-item>
            <el-form-item label="Agent 状态">
              <el-switch v-model="form.enabled" active-text="启用" inactive-text="停用" />
            </el-form-item>
          </div>

          <div class="form-grid">
            <el-form-item label="最大步骤">
              <el-input-number v-model="form.max_steps" :min="1" :max="12" style="width: 100%" />
            </el-form-item>
            <el-form-item label="超时时间（秒）">
              <el-input-number
                v-model="form.timeout_seconds"
                :min="5"
                :max="180"
                style="width: 100%"
              />
            </el-form-item>
          </div>

          <el-form-item label="允许使用的工具">
            <el-checkbox-group v-model="form.enabled_tools" class="tool-grid">
              <el-checkbox
                v-for="tool in selectedAgent.tools"
                :key="tool.name"
                :value="tool.name"
              >
                <span>{{ tool.title }}</span>
                <code>{{ tool.name }}</code>
              </el-checkbox>
            </el-checkbox-group>
          </el-form-item>

          <el-form-item label="系统提示词">
            <el-input
              v-model="form.system_prompt"
              type="textarea"
              :rows="10"
              maxlength="10000"
              show-word-limit
            />
          </el-form-item>
        </el-form>
      </div>
    </section>
  </div>
</template>

<style scoped>
.orchestration {
  display: grid;
  align-items: start;
  grid-template-columns: 260px minmax(0, 1fr);
  gap: 18px;
}

.agent-list {
  display: grid;
  align-content: start;
  gap: 10px;
}

.agent-list__item {
  display: grid;
  gap: 7px;
  padding: 15px;
  border: 1px solid var(--line);
  border-radius: 12px;
  text-align: left;
  background: #fff;
  cursor: pointer;
  transition:
    border-color 0.16s ease,
    box-shadow 0.16s ease;
}

.agent-list__item:hover {
  border-color: #cddad3;
}

.agent-list__item.is-active {
  border-color: var(--brand);
  box-shadow: 0 0 0 2px var(--brand-soft);
  background: #fbfdfc;
}

.agent-arch {
  justify-self: start;
  padding: 3px 7px;
  border-radius: 5px;
  color: var(--brand);
  background: var(--brand-soft);
  font-size: 9px;
  font-weight: 700;
}

.agent-list__item b {
  color: #2f4338;
  font-size: 13px;
}

.agent-list__item small {
  display: -webkit-box;
  overflow: hidden;
  color: #87928c;
  font-size: 11px;
  line-height: 1.6;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
}

.editor {
  min-width: 0;
  padding: 22px;
  border: 1px solid var(--line);
  border-radius: 14px;
  background: #fff;
}

.editor-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  padding-bottom: 17px;
  border-bottom: 1px solid var(--line);
}

.editor-title {
  display: flex;
  align-items: center;
  gap: 10px;
}

.editor-title h2 {
  margin: 0;
  color: #263a30;
  font-size: 20px;
}

.editor-head p {
  margin: 7px 0 0;
  color: #7c8981;
  font-size: 11px;
}

.editor-actions {
  display: flex;
  align-items: center;
  gap: 10px;
}

.flow-strip {
  display: flex;
  align-items: stretch;
  gap: 8px;
  padding: 18px 0;
  overflow-x: auto;
}

.flow-node {
  min-width: 150px;
  flex: 1;
  display: grid;
  align-content: start;
  gap: 5px;
  padding: 12px;
  border: 1px solid var(--line);
  border-radius: 10px;
  background: #fbfcfb;
}

.flow-node span {
  color: #9aa49e;
  font-size: 8px;
  font-weight: 700;
  letter-spacing: 0.08em;
}

.flow-node b {
  color: #34483d;
  font-size: 12px;
}

.flow-node small {
  color: #87928c;
  font-size: 10px;
  line-height: 1.55;
}

.flow-arrow {
  flex: 0 0 auto;
  align-self: center;
  color: var(--brand);
}

.config-form {
  padding-top: 5px;
  border-top: 1px solid var(--line);
}

.form-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0 14px;
}

.form-grid--three {
  grid-template-columns: 1.3fr 1fr 0.8fr;
}

.slider-field {
  display: flex;
  width: 100%;
  align-items: center;
  gap: 12px;
}

.slider-field .el-slider {
  flex: 1;
}

.slider-field span {
  flex: 0 0 34px;
  color: #68776f;
  font-size: 11px;
}

.tool-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 7px;
  width: 100%;
}

.tool-grid code {
  margin-left: 5px;
  color: #93a099;
  font-size: 9px;
}

@media (max-width: 1050px) {
  .orchestration {
    grid-template-columns: 1fr;
  }

  .agent-list {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}

@media (max-width: 720px) {
  .agent-list,
  .form-grid,
  .form-grid--three,
  .tool-grid {
    grid-template-columns: 1fr;
  }

  .editor-head {
    flex-direction: column;
  }
}
</style>

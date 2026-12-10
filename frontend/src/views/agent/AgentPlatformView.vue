<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Cpu, Operation, Plus, Refresh } from '@element-plus/icons-vue'
import PageHeader from '@/components/PageHeader.vue'
import AgentOrchestrationView from './AgentOrchestrationView.vue'
import ModelServicesView from './ModelServicesView.vue'

const route = useRoute()
const router = useRouter()
const modelPanel = ref<InstanceType<typeof ModelServicesView> | null>(null)
const orchestrationPanel = ref<InstanceType<typeof AgentOrchestrationView> | null>(null)
const initialTab = route.query.tab === 'orchestration' ? 'orchestration' : 'models'
const activeTab = ref(initialTab)

const description = computed(() =>
  activeTab.value === 'models'
    ? '统一管理云端对话模型、本地向量服务和模型密钥边界。'
    : '配置智能体提示词、模型、知识检索、工具权限与运行边界。',
)

watch(
  () => route.query.tab,
  (value) => {
    const tab = value === 'orchestration' ? 'orchestration' : 'models'
    if (activeTab.value !== tab) activeTab.value = tab
  },
)

function changeTab(name: string | number) {
  const tab = String(name)
  activeTab.value = tab
  void router.replace({
    path: '/agents/platform',
    query: { tab },
  })
}

function refreshModels() {
  void modelPanel.value?.load()
}

function createModel() {
  modelPanel.value?.openCreate()
}

function resetOrchestration() {
  void orchestrationPanel.value?.load()
}

</script>

<template>
  <div class="page-shell">
    <PageHeader
      eyebrow="AGENT PLATFORM"
      title="智能体平台"
      :description="description"
    >
      <template v-if="activeTab === 'models'">
        <el-button :icon="Refresh" @click="refreshModels">刷新</el-button>
        <el-button type="primary" :icon="Plus" @click="createModel">
          新增模型服务
        </el-button>
      </template>
      <template v-else>
        <el-button :icon="Refresh" @click="resetOrchestration">刷新</el-button>
      </template>
    </PageHeader>

    <section class="surface platform-shell">
      <el-tabs v-model="activeTab" class="platform-tabs" @tab-change="changeTab">
        <el-tab-pane name="models">
          <template #label>
            <span class="tab-label"><Cpu /> 模型服务管理</span>
          </template>
          <ModelServicesView ref="modelPanel" embedded />
        </el-tab-pane>
        <el-tab-pane name="orchestration">
          <template #label>
            <span class="tab-label"><Operation /> 智能体编排</span>
          </template>
          <AgentOrchestrationView ref="orchestrationPanel" embedded />
        </el-tab-pane>
      </el-tabs>
    </section>
  </div>
</template>

<style scoped>
.platform-shell {
  overflow: hidden;
  padding: 0 24px 24px;
}

.platform-tabs :deep(.el-tabs__header) {
  margin: 0 -24px 22px;
  padding: 0 24px;
}

.platform-tabs :deep(.el-tabs__item) {
  height: 58px;
  font-size: 14px;
  font-weight: 650;
}

.tab-label {
  display: inline-flex;
  align-items: center;
  gap: 7px;
}

.tab-label :deep(svg) {
  width: 16px;
  height: 16px;
}

.platform-tabs :deep(.page-shell) {
  gap: 18px;
}
</style>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { CopyDocument, Refresh } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import { systemApi } from '@/api'
import PageHeader from '@/components/PageHeader.vue'
import type { LogFileInfo } from '@/types'

const activeFile = ref<'error' | 'app'>('error')
const lineCount = ref(200)
const keyword = ref('')
const autoRefresh = ref(true)
const loading = ref(false)
const lines = ref<string[]>([])
const files = ref<LogFileInfo[]>([])
const logDir = ref('')
const matched = ref(0)
const truncated = ref(false)

let timer: ReturnType<typeof setInterval> | undefined

const subtitle = computed(() => {
  const target = files.value.find((item) => item.key === activeFile.value)
  if (!target?.exists) return '日志文件尚未生成'
  const size = target.size > 1024 * 1024
    ? `${(target.size / 1024 / 1024).toFixed(1)} MB`
    : `${Math.max(1, Math.round(target.size / 1024))} KB`
  return `${target.name} · ${size} · ${matched.value} 行匹配`
})

function levelClass(line: string) {
  if (/\|\s+ERROR\s+\|/.test(line)) return 'log-line--error'
  if (/\|\s+WARNING\s+\|/.test(line)) return 'log-line--warn'
  return ''
}

async function load(silent = false) {
  if (!silent) loading.value = true
  try {
    const { data } = await systemApi.tailLog({
      file: activeFile.value,
      lines: lineCount.value,
      keyword: keyword.value || undefined,
    })
    lines.value = data.lines
    files.value = data.files
    matched.value = data.matched
    truncated.value = data.truncated
  } catch {
    // 错误提示由 http 拦截器统一弹出，这里只保留已有内容
  } finally {
    loading.value = false
  }
}

async function loadFiles() {
  try {
    const { data } = await systemApi.logFiles()
    files.value = data.files
    logDir.value = data.log_dir
  } catch {
    // 忽略：没有权限或后端未启动时，页面仍可手动刷新
  }
}

function syncTimer() {
  if (timer) {
    clearInterval(timer)
    timer = undefined
  }
  if (autoRefresh.value) {
    timer = setInterval(() => void load(true), 5000)
  }
}

async function copyAll() {
  if (!lines.value.length) return
  try {
    await navigator.clipboard.writeText(lines.value.join('\n'))
    ElMessage.success('已复制当前日志')
  } catch {
    ElMessage.warning('浏览器拒绝访问剪贴板，请手动选中复制')
  }
}

watch(autoRefresh, syncTimer)
watch([activeFile, lineCount], () => void load())

onMounted(async () => {
  await Promise.all([loadFiles(), load()])
  syncTimer()
})

onBeforeUnmount(() => {
  if (timer) clearInterval(timer)
})
</script>

<template>
  <div class="page-shell">
    <PageHeader
      eyebrow="SYSTEM LOG"
      title="系统运行日志"
      description="请求、异常与慢调用都带同一个 request_id，可直接按它串起整条链路。页面只读文件尾部，不加载全量日志。"
    >
      <el-switch v-model="autoRefresh" active-text="自动刷新" />
      <el-button :icon="Refresh" :loading="loading" @click="load()">刷新</el-button>
    </PageHeader>

    <section class="surface">
      <div class="surface-head">
        <div>
          <h2 class="surface-title">{{ activeFile === 'error' ? '错误日志' : '应用日志' }}</h2>
          <p class="surface-subtitle">{{ subtitle }}</p>
        </div>
        <div class="head-tools">
          <el-radio-group v-model="activeFile">
            <el-radio-button value="error">仅错误</el-radio-button>
            <el-radio-button value="app">全部</el-radio-button>
          </el-radio-group>
          <el-select v-model="lineCount" style="width: 110px">
            <el-option :value="100" label="最近 100 行" />
            <el-option :value="200" label="最近 200 行" />
            <el-option :value="500" label="最近 500 行" />
            <el-option :value="1000" label="最近 1000 行" />
          </el-select>
          <el-input
            v-model="keyword"
            clearable
            placeholder="关键字或 request_id"
            style="width: 210px"
            @keyup.enter="load()"
            @clear="load()"
          />
        </div>
      </div>

      <div v-loading="loading" class="log-view">
        <div
          v-for="(line, index) in lines"
          :key="index"
          :class="['log-line', levelClass(line)]"
        >{{ line }}</div>
        <p v-if="!lines.length && !loading" class="empty-hint">
          暂无日志。触发一次接口请求后再刷新。
        </p>
      </div>

      <div class="log-foot">
        <span class="log-meta">
          {{ matched }} 行匹配 · 显示最近 {{ lines.length }} 行<template v-if="truncated"> · 文件较长，仅取尾部</template>
        </span>
        <span class="log-meta log-meta--path">{{ logDir }}</span>
        <el-button link :icon="CopyDocument" @click="copyAll">复制</el-button>
      </div>
    </section>
  </div>
</template>

<style scoped>
.head-tools {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.log-view {
  max-height: 58vh;
  min-height: 220px;
  overflow: auto;
  padding: 14px 18px;
  background: #fbfcfb;
  border-top: 1px solid #eef2ef;
  border-bottom: 1px solid #eef2ef;
}

.log-line {
  padding: 1px 0;
  color: #4f6257;
  font: 11px/1.75 "Cascadia Code", Consolas, monospace;
  white-space: pre-wrap;
  word-break: break-all;
}

.log-line--warn {
  color: #8a6220;
  background: #fdf7ea;
}

.log-line--error {
  color: #a33a3a;
  background: #fdf0f0;
}

.log-foot {
  display: flex;
  align-items: center;
  gap: 14px;
  padding: 10px 18px;
}

.log-meta {
  color: #8b9690;
  font-size: 10px;
}

.log-meta--path {
  margin-left: auto;
  overflow: hidden;
  max-width: 40%;
  text-overflow: ellipsis;
  white-space: nowrap;
}
</style>

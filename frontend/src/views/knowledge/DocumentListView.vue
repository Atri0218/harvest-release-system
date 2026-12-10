<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import type { UploadFile } from 'element-plus'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Document, Refresh, Search, Upload, View } from '@element-plus/icons-vue'
import { knowledgeApi } from '@/api'
import PageHeader from '@/components/PageHeader.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { useAuthStore } from '@/stores/auth'
import type { KnowledgeChunk, KnowledgeDocument, KnowledgeStats, RetrievedChunk } from '@/types'

const auth = useAuthStore()
const loading = ref(false)
const items = ref<KnowledgeDocument[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(10)
const statusFilter = ref('')
const keyword = ref('')
const stats = ref<KnowledgeStats | null>(null)
const statsLoading = ref(false)
const uploadVisible = ref(false)
const uploading = ref(false)
const selectedFile = ref<File | null>(null)
const visibility = ref<'global' | 'base'>('global')
const chunkVisible = ref(false)
const chunkLoading = ref(false)
const chunks = ref<KnowledgeChunk[]>([])
const activeDocument = ref<KnowledgeDocument | null>(null)
const editingDocument = ref<KnowledgeDocument | null>(null)
const actionDocumentId = ref<number | null>(null)
const searchVisible = ref(false)
const searching = ref(false)
const searchQuery = ref('')
const searchMode = ref<'vector' | 'bm25' | 'hybrid'>('hybrid')
const searchTopK = ref(5)
const searchResults = ref<RetrievedChunk[]>([])
let pollTimer: number | undefined

const canManage = computed(() => ['admin', 'data_steward', 'qc'].includes(auth.user?.role || ''))
const hasProcessing = computed(() => items.value.some((item) => item.status === 'processing'))

const EXT_LABELS: Record<string, string> = {
  '.md': 'Markdown',
  '.pdf': 'PDF',
  '.docx': 'Word',
  '.txt': '纯文本',
}

function extLabel(ext: string) {
  return EXT_LABELS[ext.toLowerCase()] || ext.replace('.', '').toUpperCase() || '未知'
}

function formatNumber(value: number | null | undefined) {
  if (value === null || value === undefined) return '—'
  return value.toLocaleString('zh-CN')
}

async function loadStats() {
  statsLoading.value = true
  try {
    const { data } = await knowledgeApi.stats()
    stats.value = data
  } finally {
    statsLoading.value = false
  }
}

async function load(silent = false) {
  if (!silent) loading.value = true
  try {
    const { data } = await knowledgeApi.list({
      page: page.value,
      page_size: pageSize.value,
      status: statusFilter.value || undefined,
      keyword: keyword.value.trim() || undefined,
    })
    items.value = data.items
    total.value = data.total
    configurePolling()
  } finally {
    if (!silent) loading.value = false
  }
}

function applyFilter() {
  page.value = 1
  load()
}

async function refreshAll() {
  await Promise.all([load(), loadStats()])
}

function configurePolling() {
  if (pollTimer) window.clearInterval(pollTimer)
  pollTimer = undefined
  if (hasProcessing.value) {
    pollTimer = window.setInterval(async () => {
      await load(true)
      if (!hasProcessing.value) {
        if (pollTimer) window.clearInterval(pollTimer)
        pollTimer = undefined
        await loadStats()
      }
    }, 4000)
  }
}

function onFileChange(file: UploadFile) {
  selectedFile.value = file.raw || null
}

function onFileRemove() {
  selectedFile.value = null
}

function openUpload(document?: KnowledgeDocument) {
  editingDocument.value = document || null
  selectedFile.value = null
  visibility.value = document?.visibility === 'base' ? 'base' : 'global'
  uploadVisible.value = true
}

async function submitUpload() {
  if (!selectedFile.value) {
    ElMessage.warning('请先选择文档')
    return
  }
  uploading.value = true
  try {
    const form = new FormData()
    form.append('file', selectedFile.value)
    form.append('visibility', visibility.value)
    if (editingDocument.value) {
      await knowledgeApi.replace(editingDocument.value.id, form)
      ElMessage.success('新版本已上传，正在重建索引')
    } else {
      await knowledgeApi.upload(form)
      ElMessage.success('文档已上传，正在后台建立索引')
    }
    uploadVisible.value = false
    page.value = 1
    await refreshAll()
  } finally {
    uploading.value = false
  }
}

async function reindex(row: KnowledgeDocument) {
  actionDocumentId.value = row.id
  try {
    await knowledgeApi.reindex(row.id)
    ElMessage.success('已开始重建索引')
    await refreshAll()
  } finally {
    actionDocumentId.value = null
  }
}

function onRowCommand(command: string, row: KnowledgeDocument) {
  if (command === 'replace') openUpload(row)
  if (command === 'delete') remove(row)
}

async function preview(row: KnowledgeDocument) {
  activeDocument.value = row
  chunkVisible.value = true
  chunkLoading.value = true
  try {
    const { data } = await knowledgeApi.chunks(row.id)
    chunks.value = data
  } finally {
    chunkLoading.value = false
  }
}

async function remove(row: KnowledgeDocument) {
  await ElMessageBox.confirm(
    `删除“${row.filename}”后，其历史片段将不再参与检索。`,
    '删除知识文档',
    {
      confirmButtonText: '确认删除',
      cancelButtonText: '取消',
      type: 'warning',
    },
  )
  await knowledgeApi.remove(row.id)
  ElMessage.success('文档已删除')
  if (items.value.length === 1 && page.value > 1) page.value -= 1
  await refreshAll()
}

function openSearch() {
  searchQuery.value = ''
  searchMode.value = 'hybrid'
  searchResults.value = []
  searchVisible.value = true
}

async function runSearch() {
  if (searchQuery.value.trim().length < 2) {
    ElMessage.warning('请输入至少两个字符的检索问题')
    return
  }
  searching.value = true
  try {
    const { data } = await knowledgeApi.search({
      query: searchQuery.value.trim(),
      top_k: searchTopK.value,
      mode: searchMode.value,
    })
    searchResults.value = data.items
  } finally {
    searching.value = false
  }
}

function onPageChange(value: number) {
  page.value = value
  load()
}

onMounted(() => {
  load()
  loadStats()
})
onBeforeUnmount(() => {
  if (pollTimer) window.clearInterval(pollTimer)
})
</script>

<template>
  <div class="page-shell">
    <PageHeader
      eyebrow="质量知识"
      title="制度文档"
      description="管理制度、检测规范和案例资料，查看真实分块与索引状态。"
    >
      <el-button :icon="Refresh" :loading="loading" @click="refreshAll">刷新</el-button>
      <el-button :icon="Search" @click="openSearch">检索测试</el-button>
    </PageHeader>

    <section v-loading="statsLoading" class="kb-stats">
      <article class="kb-stat">
        <p class="kb-stat__label">文档总数</p>
        <p class="kb-stat__value">{{ stats?.document_total ?? '—' }}</p>
        <p class="kb-stat__hint">不含已删除文档</p>
      </article>
      <article class="kb-stat">
        <p class="kb-stat__label">已就绪</p>
        <p class="kb-stat__value">{{ stats?.ready_count ?? '—' }}</p>
        <p class="kb-stat__hint">
          {{ stats?.processing_count ? `${stats.processing_count} 份处理中` : '可进入检索' }}
        </p>
      </article>
      <article class="kb-stat">
        <p class="kb-stat__label">分块数</p>
        <p class="kb-stat__value">{{ formatNumber(stats?.chunk_total) }}</p>
        <p class="kb-stat__hint">共 {{ formatNumber(stats?.char_total) }} 字符</p>
      </article>
      <article class="kb-stat">
        <p class="kb-stat__label">向量条数</p>
        <p class="kb-stat__value">{{ formatNumber(stats?.vector_total) }}</p>
        <p class="kb-stat__hint">Chroma 集合实时计数</p>
      </article>
      <article class="kb-stat">
        <p class="kb-stat__label">嵌入服务</p>
        <p
          class="kb-stat__value kb-stat__value--text"
          :class="{ 'is-bad': stats && !stats.embedding_ready }"
        >
          {{ stats?.embedding_status ?? '—' }}
        </p>
        <p class="kb-stat__hint">{{ stats?.embedding_model ?? '—' }}</p>
      </article>
      <article class="kb-stat">
        <p class="kb-stat__label">生成模型</p>
        <p class="kb-stat__value kb-stat__value--text">{{ stats?.chat_model ?? '—' }}</p>
        <p class="kb-stat__hint">问答与评估共用</p>
      </article>
    </section>

    <section class="surface document-panel">
      <div class="surface-head">
        <div>
          <h2 class="surface-title">知识库文档</h2>
          <p class="surface-subtitle">
            已入库文档的解析、分块与索引状态，仅“已就绪”的当前版本参与检索
          </p>
        </div>
        <div class="toolbar">
          <el-input
            v-model="keyword"
            placeholder="文件名 / 来源路径"
            clearable
            style="width: 184px"
            @keyup.enter="applyFilter"
            @clear="applyFilter"
          />
          <el-select
            v-model="statusFilter"
            placeholder="全部状态"
            clearable
            style="width: 118px"
            @change="applyFilter"
          >
            <el-option label="已就绪" value="ready" />
            <el-option label="处理中" value="processing" />
            <el-option label="处理失败" value="failed" />
          </el-select>
          <el-button :icon="Search" @click="applyFilter">查询</el-button>
          <el-button v-if="canManage" type="primary" :icon="Upload" @click="openUpload()">
            导入文档
          </el-button>
          <span class="record-count">{{ total }} 份</span>
        </div>
      </div>

      <el-table v-loading="loading" :data="items" size="large">
        <el-table-column label="文档名称" min-width="250">
          <template #default="{ row }">
            <button class="document-cell" type="button" @click="preview(row)">
              <span class="document-cell__icon"><Document /></span>
              <span>
                <b>{{ row.filename }}</b>
                <small>
                  {{ row.visibility === 'global' ? '全局资料' : '基地资料' }}
                  <template v-if="row.version_no"> · v{{ row.version_no }}</template>
                </small>
              </span>
            </button>
          </template>
        </el-table-column>
        <el-table-column label="类型" width="96">
          <template #default="{ row }">
            <span class="type-tag">{{ extLabel(row.file_ext) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="126">
          <template #default="{ row }">
            <el-tooltip v-if="row.failed_reason" :content="row.failed_reason" placement="top">
              <StatusBadge :status="row.status" />
            </el-tooltip>
            <StatusBadge v-else :status="row.status" />
          </template>
        </el-table-column>
        <el-table-column label="分块数" width="88" align="right">
          <template #default="{ row }">
            <span class="tabular">{{ row.chunk_count }}</span>
          </template>
        </el-table-column>
        <el-table-column label="字符数" width="100" align="right">
          <template #default="{ row }">
            <span class="tabular">{{ formatNumber(row.char_count) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="嵌入模型" width="118">
          <template #default="{ row }">
            <span v-if="row.embedding_model" class="model-tag">{{ row.embedding_model }}</span>
            <span v-else class="muted">—</span>
          </template>
        </el-table-column>
        <el-table-column label="来源路径" min-width="190">
          <template #default="{ row }">
            <el-tooltip v-if="row.source_path" :content="row.source_path" placement="top">
              <span class="source-path">{{ row.source_path }}</span>
            </el-tooltip>
            <span v-else class="muted">—</span>
          </template>
        </el-table-column>
        <el-table-column label="失败原因" min-width="150">
          <template #default="{ row }">
            <el-tooltip v-if="row.failed_reason" :content="row.failed_reason" placement="top">
              <span class="fail-reason">{{ row.failed_reason }}</span>
            </el-tooltip>
            <span v-else class="muted">—</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="228" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" :icon="View" @click="preview(row)">预览分块</el-button>
            <el-button
              v-if="canManage"
              link
              :loading="actionDocumentId === row.id"
              @click="reindex(row)"
            >
              重新入库
            </el-button>
            <el-dropdown v-if="canManage" trigger="click" @command="(cmd: string) => onRowCommand(cmd, row)">
              <el-button link>更多</el-button>
              <template #dropdown>
                <el-dropdown-menu>
                  <el-dropdown-item command="replace">替换文件</el-dropdown-item>
                  <el-dropdown-item command="delete" divided>删除</el-dropdown-item>
                </el-dropdown-menu>
              </template>
            </el-dropdown>
          </template>
        </el-table-column>
      </el-table>

      <div v-if="!loading && !items.length" class="empty-hint">
        暂无知识文档。导入第一份制度或检测规范后即可开始检索。
      </div>

      <div class="table-footer">
        <el-pagination
          background
          layout="total, prev, pager, next"
          :total="total"
          :page-size="pageSize"
          :current-page="page"
          @current-change="onPageChange"
        />
      </div>
    </section>

    <el-dialog v-model="uploadVisible" :title="editingDocument ? '替换知识文档' : '导入知识文档'" width="520px" destroy-on-close>
      <div class="dialog-intro">
        {{ editingDocument ? '新文件将建立新版本，成功后旧版本片段停止检索。' : '文件上传后将在后台解析、分块并调用 Ollama 建立向量索引。' }}
      </div>
      <el-upload
        drag
        :auto-upload="false"
        :limit="1"
        accept=".pdf,.docx,.md,.txt"
        :on-change="onFileChange"
        :on-remove="onFileRemove"
      >
        <el-icon class="upload-icon"><Upload /></el-icon>
        <div class="el-upload__text">拖放文件到这里，或<em>点击选择</em></div>
        <template #tip>
          <div class="el-upload__tip">支持 PDF、DOCX、Markdown、TXT，单个文件不超过 10MB。</div>
        </template>
      </el-upload>
      <el-form label-position="top" class="visibility-form">
        <el-form-item label="资料范围">
          <el-radio-group v-model="visibility">
            <el-radio-button value="global">全局资料</el-radio-button>
            <el-radio-button value="base">当前基地</el-radio-button>
          </el-radio-group>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="uploadVisible = false">取消</el-button>
        <el-button type="primary" :loading="uploading" @click="submitUpload">{{ editingDocument ? '上传新版本' : '开始导入' }}</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="searchVisible" title="知识检索测试" width="760px">
      <div class="search-controls">
        <el-input v-model="searchQuery" placeholder="输入制度或业务问题" @keyup.enter="runSearch" />
        <el-select v-model="searchMode" style="width: 130px">
          <el-option label="混合检索" value="hybrid" />
          <el-option label="向量检索" value="vector" />
          <el-option label="BM25" value="bm25" />
        </el-select>
        <el-select v-model="searchTopK" style="width: 92px">
          <el-option v-for="k in [3, 5, 8, 10]" :key="k" :value="k" :label="`Top ${k}`" />
        </el-select>
        <el-button type="primary" :loading="searching" @click="runSearch">检索</el-button>
      </div>
      <div v-loading="searching" class="search-results">
        <article v-for="(item, index) in searchResults" :key="item.chunk_id">
          <div>
            <b>#{{ index + 1 }} {{ item.document_title }}</b>
            <span>片段 {{ item.chunk_no }}</span>
            <span v-if="item.page_no">第 {{ item.page_no }} 页</span>
            <span>分数 {{ item.score }}</span>
          </div>
          <p>{{ item.content }}</p>
        </article>
        <el-empty v-if="!searching && searchQuery && !searchResults.length" description="未检索到满足阈值的片段" />
      </div>
    </el-dialog>

    <el-drawer v-model="chunkVisible" size="680px" :with-header="false">
      <div class="chunk-drawer">
        <div class="drawer-heading">
          <div>
            <div class="eyebrow">CHUNK PREVIEW</div>
            <h2>{{ activeDocument?.filename }}</h2>
            <p>当前版本共 {{ chunks.length }} 个文本片段</p>
          </div>
          <el-button @click="chunkVisible = false">关闭</el-button>
        </div>
        <div v-loading="chunkLoading" class="chunk-list">
          <article v-for="chunk in chunks" :key="chunk.id" class="chunk-card">
            <div class="chunk-card__meta">
              <b>片段 {{ chunk.chunk_no }}</b>
              <span>{{ chunk.content.length }} 字符</span>
              <span v-if="chunk.page_no">第 {{ chunk.page_no }} 页</span>
              <span v-if="chunk.section">{{ chunk.section }}</span>
            </div>
            <p>{{ chunk.content }}</p>
          </article>
          <el-empty v-if="!chunkLoading && !chunks.length" description="暂无可预览片段" />
        </div>
      </div>
    </el-drawer>
  </div>
</template>

<style scoped>
.kb-stats {
  display: grid;
  grid-template-columns: repeat(6, minmax(0, 1fr));
  gap: 10px;
  margin-bottom: 16px;
}

.kb-stat {
  padding: 14px 16px;
  border: 1px solid #e8ede9;
  border-radius: 12px;
  background: #fff;
}

.kb-stat__label {
  margin: 0;
  color: #8b9690;
  font-size: 11px;
}

.kb-stat__value {
  margin: 6px 0 0;
  color: #293d32;
  font-size: 24px;
  font-weight: 500;
  line-height: 1.2;
}

.kb-stat__value--text {
  font-size: 16px;
  line-height: 1.7;
  word-break: break-all;
}

.kb-stat__value.is-bad {
  color: #b4492f;
}

.kb-stat__hint {
  margin: 4px 0 0;
  overflow: hidden;
  color: #9aa5a0;
  font-size: 10px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.surface-head .toolbar {
  flex-wrap: wrap;
  justify-content: flex-end;
}

.type-tag,
.model-tag {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 10px;
}

.type-tag {
  color: #4a6357;
  background: #f1f5f2;
}

.model-tag {
  color: #2f6f5b;
  background: #eaf2ee;
}

.source-path,
.fail-reason {
  display: block;
  overflow: hidden;
  max-width: 100%;
  font-size: 11px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.source-path {
  color: #6b7a72;
}

.fail-reason {
  color: #b4492f;
}

.muted {
  color: #a6b0aa;
}

.document-panel {
  overflow: hidden;
}

.record-count {
  color: var(--muted);
  font-size: 12px;
}

.document-cell {
  display: flex;
  width: 100%;
  align-items: center;
  gap: 11px;
  padding: 0;
  border: 0;
  text-align: left;
  background: transparent;
  cursor: pointer;
}

.document-cell__icon {
  display: grid;
  width: 35px;
  height: 35px;
  flex: 0 0 auto;
  place-items: center;
  border-radius: 9px;
  color: var(--brand);
  background: #eef4f0;
}

.document-cell__icon :deep(svg) {
  width: 16px;
}

.document-cell > span:last-child {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 3px;
}

.document-cell b {
  overflow: hidden;
  color: #2d4036;
  font-size: 13px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.document-cell small {
  color: #919b95;
  font-size: 10px;
}

.table-footer {
  display: flex;
  justify-content: flex-end;
  padding: 16px 20px;
  border-top: 1px solid var(--line);
}

.dialog-intro {
  margin-bottom: 18px;
  padding: 12px 14px;
  border-radius: 10px;
  color: #607067;
  background: #f5f8f6;
  font-size: 12px;
  line-height: 1.7;
}

.upload-icon {
  margin-bottom: 8px;
  color: var(--brand);
  font-size: 34px;
}

.visibility-form {
  margin-top: 20px;
}

.chunk-drawer {
  min-height: 100%;
  padding: 28px;
  background: #f8faf8;
}

.drawer-heading {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 18px;
  margin-bottom: 20px;
}

.drawer-heading h2 {
  margin: 8px 0 5px;
  color: #22352c;
  font-size: 22px;
  letter-spacing: -0.03em;
}

.drawer-heading p {
  margin: 0;
  color: var(--muted);
  font-size: 12px;
}

.chunk-list {
  display: grid;
  gap: 12px;
  min-height: 180px;
}

.search-controls {
  display: flex;
  gap: 8px;
  margin-bottom: 16px;
}

.search-results {
  display: grid;
  gap: 9px;
  min-height: 120px;
  max-height: 520px;
  overflow: auto;
}

.search-results article {
  padding: 13px;
  border: 1px solid var(--line);
  border-radius: 10px;
}

.search-results article > div {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}

.search-results b {
  color: #30453a;
  font-size: 11px;
}

.search-results span {
  padding: 2px 6px;
  border-radius: 5px;
  color: #718078;
  background: #f2f5f3;
  font-size: 8px;
}

.search-results p {
  margin: 8px 0 0;
  color: #56655d;
  font-size: 10px;
  line-height: 1.75;
  white-space: pre-wrap;
}

.chunk-card {
  padding: 16px;
  border: 1px solid var(--line);
  border-radius: 12px;
  background: #fff;
}

.chunk-card__meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-bottom: 10px;
}

.chunk-card__meta b {
  color: var(--brand);
  font-size: 12px;
}

.chunk-card__meta span {
  padding: 2px 7px;
  border-radius: 999px;
  color: #818c86;
  background: #f2f5f3;
  font-size: 10px;
}

.chunk-card p {
  margin: 0;
  color: #45544c;
  font-size: 12px;
  line-height: 1.8;
  white-space: pre-wrap;
}

@media (max-width: 1280px) {
  .kb-stats {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}

@media (max-width: 760px) {
  .kb-stats {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .surface-head {
    flex-direction: column;
  }
}
</style>

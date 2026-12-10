<script setup lang="ts">
import { computed, nextTick, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  ChatDotRound,
  Delete,
  Document,
  Plus,
  Promotion,
  Refresh,
} from '@element-plus/icons-vue'
import { chatApi, knowledgeApi } from '@/api'
import PageHeader from '@/components/PageHeader.vue'
import type {
  ChatMessage,
  Citation,
  Conversation,
  KnowledgeDocument,
} from '@/types'
import { formatDate } from '@/utils/format'

const conversations = ref<Conversation[]>([])
const selectedId = ref<number | null>(null)
const messages = ref<ChatMessage[]>([])
const documents = ref<KnowledgeDocument[]>([])
const documentTotal = ref(0)
const question = ref('')
const sending = ref(false)
const loadingConversation = ref(false)
const messagesEl = ref<HTMLDivElement>()
const citationDrawer = ref(false)
const activeCitations = ref<Citation[]>([])

const activeConversation = computed(
  () => conversations.value.find((item) => item.id === selectedId.value) || null,
)
const readyDocuments = computed(() => documents.value.filter((item) => item.status === 'ready'))

const suggestions = [
  '安全间隔期不足时应该如何处理？',
  '批次人工放行需要满足哪些条件？',
  '检测记录缺失时能否开具合格证？',
]

async function loadInitial() {
  const [conversationResult, documentResult] = await Promise.all([
    chatApi.conversations(),
    knowledgeApi.list({ page: 1, page_size: 5, status: 'ready' }),
  ])
  conversations.value = conversationResult.data
  documents.value = documentResult.data.items
  documentTotal.value = documentResult.data.total
  if (conversations.value.length) {
    await selectConversation(conversations.value[0].id)
  }
}

async function refreshConversations() {
  const { data } = await chatApi.conversations()
  conversations.value = data
}

async function selectConversation(id: number) {
  selectedId.value = id
  loadingConversation.value = true
  try {
    const { data } = await chatApi.conversation(id)
    messages.value = data.messages
    scrollToBottom()
  } finally {
    loadingConversation.value = false
  }
}

async function newConversation() {
  selectedId.value = null
  messages.value = []
  question.value = ''
  await nextTick()
}

async function removeConversation(conversation: Conversation) {
  await ElMessageBox.confirm(`删除会话“${conversation.title}”？`, '删除会话', {
    confirmButtonText: '删除',
    cancelButtonText: '取消',
    type: 'warning',
  })
  await chatApi.removeConversation(conversation.id)
  if (selectedId.value === conversation.id) {
    await newConversation()
  }
  await refreshConversations()
}

async function send(text?: string) {
  const content = (text ?? question.value).trim()
  if (!content || sending.value) return
  sending.value = true
  question.value = ''
  const optimistic: ChatMessage = {
    id: -Date.now(),
    conversation_id: selectedId.value || 0,
    role: 'user',
    content,
    citations_json: [],
    created_at: new Date().toISOString(),
  }
  messages.value.push(optimistic)
  scrollToBottom()
  try {
    const { data } = await chatApi.send({
      content,
      conversation_id: selectedId.value,
    })
    if (!selectedId.value) {
      selectedId.value = data.conversation.id
    }
    await refreshConversations()
    await selectConversation(data.conversation.id)
  } catch {
    messages.value = messages.value.filter((item) => item.id !== optimistic.id)
    question.value = content
  } finally {
    sending.value = false
  }
}

function showCitations(citations: Citation[]) {
  activeCitations.value = citations
  citationDrawer.value = true
}

function scrollToBottom() {
  nextTick(() => {
    if (messagesEl.value) {
      messagesEl.value.scrollTop = messagesEl.value.scrollHeight
    }
  })
}

function handleKeydown(event: KeyboardEvent) {
  if (event.key === 'Enter' && !event.shiftKey) {
    event.preventDefault()
    send()
  }
}

onMounted(loadInitial)
</script>

<template>
  <div class="page-shell ask-shell">
    <PageHeader
      eyebrow="质量知识"
      title="智能问答"
      description="回答严格基于实际检索片段，并保留文档、分块与页码出处。"
    >
      <el-button :icon="Plus" @click="newConversation">新对话</el-button>
    </PageHeader>

    <section class="ask-layout surface">
      <aside class="conversation-pane">
        <div class="pane-heading">
          <span>会话历史</span>
          <el-button circle text :icon="Refresh" @click="refreshConversations" />
        </div>
        <div class="conversation-list">
          <button
            v-for="conversation in conversations"
            :key="conversation.id"
            class="conversation-item"
            :class="{ 'is-active': selectedId === conversation.id }"
            type="button"
            @click="selectConversation(conversation.id)"
          >
            <span class="conversation-item__icon"><ChatDotRound /></span>
            <span class="conversation-item__copy">
              <b>{{ conversation.title }}</b>
              <small>{{ formatDate(conversation.updated_at, true) }}</small>
            </span>
            <el-button
              class="conversation-item__delete"
              circle
              text
              :icon="Delete"
              @click.stop="removeConversation(conversation)"
            />
          </button>
        </div>
        <div class="conversation-empty" v-if="!conversations.length">
          暂无历史会话
        </div>
      </aside>

      <main class="chat-pane">
        <div class="chat-pane__head">
          <div>
            <h2>{{ activeConversation?.title || '新对话' }}</h2>
            <span><i /> 已连接 {{ documentTotal }} 份可用资料</span>
          </div>
          <span class="chat-model">Qwen · RAG</span>
        </div>

        <div ref="messagesEl" v-loading="loadingConversation" class="message-list">
          <div v-if="!messages.length" class="chat-welcome">
            <span class="chat-welcome__mark"><ChatDotRound /></span>
            <h3>询问知识库里的制度与规范</h3>
            <p>系统会先检索资料，再生成带来源的回答。资料不足时会明确说明。</p>
            <div class="suggestion-list">
              <button
                v-for="item in suggestions"
                :key="item"
                type="button"
                @click="send(item)"
              >
                {{ item }}
              </button>
            </div>
          </div>

          <article
            v-for="message in messages"
            :key="message.id"
            class="message"
            :class="`message--${message.role}`"
          >
            <div class="message__avatar">
              {{ message.role === 'assistant' ? '收' : '我' }}
            </div>
            <div class="message__body">
              <div class="message__name">
                {{ message.role === 'assistant' ? '采收放行助手' : '你' }}
                <span>{{ formatDate(message.created_at, true) }}</span>
              </div>
              <div class="message__content">{{ message.content }}</div>
              <button
                v-if="message.citations_json?.length"
                class="citation-button"
                type="button"
                @click="showCitations(message.citations_json)"
              >
                <Document />
                查看 {{ message.citations_json.length }} 条资料出处
              </button>
            </div>
          </article>
        </div>

        <div class="composer">
          <textarea
            v-model="question"
            rows="2"
            placeholder="向知识库提问…"
            :disabled="sending"
            @keydown="handleKeydown"
          />
          <div class="composer__footer">
            <span>AI 生成内容请结合原始资料核对</span>
            <el-button
              type="primary"
              circle
              :icon="Promotion"
              :loading="sending"
              :disabled="!question.trim()"
              @click="send()"
            />
          </div>
        </div>
      </main>

      <aside class="knowledge-pane">
        <div class="knowledge-overview">
          <div class="knowledge-overview__head">
            <span>知识库概览</span>
            <router-link to="/knowledge/documents">管理</router-link>
          </div>
          <div class="knowledge-count">
            <strong>{{ documentTotal }}</strong>
            <span>份可用资料</span>
          </div>
          <p>回答仅基于当前账号有权访问的文档和当前版本片段。</p>
          <div class="document-mini-list">
            <div v-for="document in readyDocuments" :key="document.id">
              <span><Document /></span>
              <div>
                <b>{{ document.filename }}</b>
                <small>{{ document.chunk_count }} 个片段</small>
              </div>
            </div>
          </div>
        </div>
      </aside>
    </section>

    <el-drawer v-model="citationDrawer" title="资料出处" size="620px">
      <div class="citation-list">
        <article v-for="citation in activeCitations" :key="citation.citation_id">
          <div>
            <b>{{ citation.document_title }}</b>
            <span>[{{ citation.citation_id }}] 片段 {{ citation.chunk_no }}</span>
            <span v-if="citation.page_no">第 {{ citation.page_no }} 页</span>
            <span>相关度 {{ Math.round(citation.score * 100) }}%</span>
          </div>
          <p>{{ citation.content }}</p>
        </article>
      </div>
    </el-drawer>
  </div>
</template>

<style scoped>
.ask-shell {
  height: calc(100vh - 142px);
  min-height: 620px;
}

.ask-layout {
  display: grid;
  flex: 1;
  min-height: 0;
  overflow: hidden;
  grid-template-columns: 218px minmax(0, 1fr) 236px;
}

.conversation-pane {
  display: flex;
  min-height: 0;
  flex-direction: column;
  border-right: 1px solid var(--line);
  background: #fafbfa;
}

.pane-heading,
.knowledge-overview__head {
  display: flex;
  height: 58px;
  align-items: center;
  justify-content: space-between;
  padding: 0 16px;
  color: #536159;
  font-size: 12px;
  font-weight: 680;
}

.conversation-list {
  min-height: 0;
  padding: 0 9px;
  overflow: auto;
}

.conversation-item {
  position: relative;
  display: flex;
  width: 100%;
  align-items: center;
  gap: 9px;
  margin-bottom: 4px;
  padding: 10px;
  border: 0;
  border-radius: 10px;
  text-align: left;
  background: transparent;
  cursor: pointer;
}

.conversation-item:hover,
.conversation-item.is-active {
  background: #edf3ef;
}

.conversation-item__icon {
  display: grid;
  width: 27px;
  height: 27px;
  flex: 0 0 auto;
  place-items: center;
  border-radius: 8px;
  color: #6a7c71;
  background: #fff;
}

.conversation-item__icon :deep(svg) {
  width: 13px;
}

.conversation-item__copy {
  display: flex;
  min-width: 0;
  flex: 1;
  flex-direction: column;
  gap: 3px;
}

.conversation-item__copy b {
  overflow: hidden;
  color: #3e4e45;
  font-size: 11px;
  font-weight: 600;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.conversation-item__copy small {
  color: #9ba49f;
  font-size: 9px;
}

.conversation-item__delete {
  display: none;
}

.conversation-item:hover .conversation-item__delete {
  display: inline-flex;
}

.conversation-empty {
  padding: 24px 16px;
  color: #a0a8a3;
  font-size: 11px;
  text-align: center;
}

.chat-pane {
  display: flex;
  min-width: 0;
  min-height: 0;
  flex-direction: column;
}

.chat-pane__head {
  display: flex;
  height: 70px;
  flex: 0 0 auto;
  align-items: center;
  justify-content: space-between;
  padding: 0 22px;
  border-bottom: 1px solid var(--line);
}

.chat-pane__head h2 {
  margin: 0 0 4px;
  color: #283b31;
  font-size: 15px;
}

.chat-pane__head span {
  display: flex;
  align-items: center;
  gap: 6px;
  color: #8a958f;
  font-size: 10px;
}

.chat-pane__head i {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: #57a275;
}

.chat-model {
  padding: 4px 8px;
  border-radius: 999px;
  color: var(--brand) !important;
  background: var(--brand-soft);
  font-weight: 650;
}

.message-list {
  flex: 1;
  min-height: 0;
  padding: 24px clamp(18px, 4vw, 54px);
  overflow: auto;
}

.chat-welcome {
  max-width: 560px;
  margin: 9vh auto 0;
  text-align: center;
}

.chat-welcome__mark {
  display: grid;
  width: 50px;
  height: 50px;
  margin: 0 auto 18px;
  place-items: center;
  border-radius: 15px;
  color: var(--brand);
  background: var(--brand-soft);
}

.chat-welcome__mark :deep(svg) {
  width: 23px;
}

.chat-welcome h3 {
  margin: 0;
  color: #263b30;
  font-size: 21px;
  letter-spacing: -0.03em;
}

.chat-welcome p {
  margin: 10px 0 20px;
  color: var(--muted);
  font-size: 12px;
  line-height: 1.8;
}

.suggestion-list {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 8px;
}

.suggestion-list button {
  padding: 8px 11px;
  border: 1px solid var(--line);
  border-radius: 9px;
  color: #65736b;
  background: #fff;
  font-size: 11px;
  cursor: pointer;
}

.suggestion-list button:hover {
  color: var(--brand);
  border-color: #bdd1c7;
}

.message {
  display: flex;
  max-width: 790px;
  gap: 11px;
  margin-bottom: 22px;
}

.message--user {
  margin-left: auto;
  flex-direction: row-reverse;
}

.message__avatar {
  display: grid;
  width: 30px;
  height: 30px;
  flex: 0 0 auto;
  place-items: center;
  border-radius: 9px;
  color: #fff;
  background: #6b8075;
  font-size: 10px;
  font-weight: 700;
}

.message--assistant .message__avatar {
  background: var(--brand);
}

.message__body {
  min-width: 0;
}

.message__name {
  margin-bottom: 6px;
  color: #6e7a74;
  font-size: 10px;
  font-weight: 650;
}

.message__name span {
  margin-left: 7px;
  color: #a3aba6;
  font-weight: 400;
}

.message__content {
  padding: 13px 15px;
  border: 1px solid #e5ebe7;
  border-radius: 4px 13px 13px;
  color: #35463d;
  background: #fff;
  font-size: 13px;
  line-height: 1.85;
  white-space: pre-wrap;
}

.message--user .message__content {
  border-color: #dfeae4;
  border-radius: 13px 4px 13px 13px;
  background: #edf4f0;
}

.citation-button {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  margin-top: 8px;
  padding: 5px 8px;
  border: 0;
  border-radius: 7px;
  color: var(--brand);
  background: #eff5f1;
  font-size: 10px;
  cursor: pointer;
}

.citation-button :deep(svg) {
  width: 12px;
}

.composer {
  margin: 0 clamp(16px, 3vw, 40px) 18px;
  padding: 12px 12px 9px 15px;
  border: 1px solid #dbe4df;
  border-radius: 14px;
  background: #fff;
  box-shadow: 0 6px 22px rgba(35, 64, 50, 0.06);
}

.composer textarea {
  width: 100%;
  min-height: 52px;
  resize: none;
  border: 0;
  outline: 0;
  color: #2b3e34;
  background: transparent;
  font-size: 13px;
  line-height: 1.7;
}

.composer__footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.composer__footer span {
  color: #a0a8a3;
  font-size: 9px;
}

.knowledge-pane {
  border-left: 1px solid var(--line);
  background: #fafbfa;
}

.knowledge-overview {
  padding-top: 61px;
}

.knowledge-overview__head {
  height: auto;
  padding: 0 18px 12px;
}

.knowledge-overview__head a {
  color: var(--brand);
  font-size: 10px;
}

.knowledge-count {
  display: flex;
  align-items: baseline;
  gap: 6px;
  padding: 12px 18px 8px;
}

.knowledge-count strong {
  color: var(--brand);
  font-size: 28px;
  letter-spacing: -0.04em;
}

.knowledge-count span {
  color: #66736c;
  font-size: 10px;
}

.knowledge-overview > p {
  margin: 0 18px 16px;
  color: #8a958f;
  font-size: 10px;
  line-height: 1.7;
}

.document-mini-list {
  display: grid;
  gap: 5px;
  padding: 0 10px;
}

.document-mini-list > div {
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 8px;
  border-radius: 9px;
  background: #fff;
}

.document-mini-list > div > span {
  color: #6c7d73;
}

.document-mini-list :deep(svg) {
  width: 13px;
}

.document-mini-list div div {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 2px;
}

.document-mini-list b {
  overflow: hidden;
  color: #56645c;
  font-size: 9px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.document-mini-list small {
  color: #9ca49f;
  font-size: 8px;
}

.citation-list {
  display: grid;
  gap: 12px;
}

.citation-list article {
  padding: 16px;
  border: 1px solid var(--line);
  border-radius: 12px;
}

.citation-list article > div {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 7px;
}

.citation-list b {
  color: #2c4035;
  font-size: 12px;
}

.citation-list span {
  padding: 2px 6px;
  border-radius: 999px;
  color: #77847c;
  background: #f1f4f2;
  font-size: 9px;
}

.citation-list p {
  margin: 10px 0 0;
  color: #526157;
  font-size: 11px;
  line-height: 1.8;
  white-space: pre-wrap;
}

@media (max-width: 1150px) {
  .ask-layout {
    grid-template-columns: 200px minmax(0, 1fr);
  }

  .knowledge-pane {
    display: none;
  }
}

@media (max-width: 760px) {
  .ask-shell {
    height: auto;
  }

  .ask-layout {
    min-height: 650px;
    grid-template-columns: 1fr;
  }

  .conversation-pane {
    display: none;
  }
}
</style>

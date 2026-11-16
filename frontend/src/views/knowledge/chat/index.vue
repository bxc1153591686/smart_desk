<script setup lang="ts">
import { nextTick, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { ChatDotRound, Delete, Plus } from '@element-plus/icons-vue'

import {
  chatApi,
  type ChatMessage,
  type ChatModel,
  type ChatSession,
  type Citation,
} from '@/api/chat'
import { formatTime } from '@/utils/format'
import { renderMarkdown, renderPlain } from '@/utils/markdown'

const SAMPLES = [
  'VPN 客户端一直停在正在连接，怎么排查？',
  '共享盘 Z 盘映射丢失后怎么重新映射？',
  '一线坐席能不能直接给总监重置账号密码？',
  '网络打印机显示脱机，队列任务打不出来怎么办？',
]

const sessions = ref<ChatSession[]>([])
const current = ref<ChatSession | null>(null)
const messages = ref<ChatMessage[]>([])
const models = ref<ChatModel[]>([])
const model = ref<string>('')
const topK = ref(5)
// 检索方式与改写开关：放在页面上而不是写死在后端，是为了让"同一问题换方式再问一次"
// 成为演示时可以直接做的事——参数对比的说服力来自现场可复现，不来自文档里的结论
const retrievalMode = ref<'vector' | 'hybrid' | 'hybrid_rerank'>('hybrid_rerank')
const rewrite = ref(true)
// 每次回答的检索信息（方式 + 追问改写结果）：只在本轮渲染，不落库——
// 它是"这次为什么这么答"的诊断信息，不是对话内容
const retrievalInfo = ref<Record<number, { mode: string; rewritten: string | null }>>({})
const draft = ref('')
const sending = ref(false)
const loadingHistory = ref(false)
const scrollRef = ref<HTMLElement | null>(null)

// ---------------- 会话 ----------------
async function loadSessions(): Promise<void> {
  const res = await chatApi.sessions({ page: 1, page_size: 50 })
  sessions.value = res.items
}

function touchSession(session: ChatSession): void {
  const idx = sessions.value.findIndex((s) => s.id === session.id)
  if (idx >= 0) sessions.value.splice(idx, 1)
  sessions.value.unshift(session)
}

async function openSession(id: number): Promise<void> {
  if (sending.value) return
  loadingHistory.value = true
  try {
    const res = await chatApi.messages(id, { page: 1, page_size: 100 })
    current.value = res.session
    messages.value = res.items
    if (res.session.model) model.value = res.session.model
    scrollToBottom()
  } finally {
    loadingHistory.value = false
  }
}

function newSession(): void {
  if (sending.value) return
  current.value = null
  messages.value = []
}

async function renameSession(session: ChatSession): Promise<void> {
  const { value } = await ElMessageBox.prompt('会话名称', '重命名', {
    inputValue: session.title ?? '',
    inputValidator: (v) => (v && v.trim().length > 0 ? true : '名称不能为空'),
  })
  const updated = await chatApi.rename(session.id, value.trim())
  touchSession(updated)
  if (current.value?.id === updated.id) current.value = updated
}

async function removeSession(session: ChatSession): Promise<void> {
  await ElMessageBox.confirm(
    `删除会话「${session.title || '新会话'}」后，列表里不再显示；历史消息仍作为审计记录保留。`,
    '删除会话',
    { type: 'warning', confirmButtonText: '删除' },
  )
  await chatApi.remove(session.id)
  sessions.value = sessions.value.filter((s) => s.id !== session.id)
  if (current.value?.id === session.id) newSession()
}

// ---------------- 提问 ----------------
async function ask(text?: string): Promise<void> {
  const question = (text ?? draft.value).trim()
  if (!question || sending.value) return
  draft.value = ''

  const tempId = -Date.now()
  messages.value.push({
    id: tempId,
    role: 'user',
    content: question,
    citations: null,
    note: null,
    result_status: null,
    exec_id: null,
    token_in: null,
    token_out: null,
    create_at: new Date().toISOString(),
  })
  scrollToBottom()
  sending.value = true
  try {
    const res = await chatApi.ask({
      question,
      session_id: current.value?.id ?? null,
      model: model.value || undefined,
      top_k: topK.value,
      retrieval_mode: retrievalMode.value,
      rewrite: rewrite.value,
    })
    const idx = messages.value.findIndex((m) => m.id === tempId)
    if (idx >= 0) messages.value.splice(idx, 1, res.question)
    messages.value.push(res.answer)
    retrievalInfo.value[res.answer.id] = {
      mode: res.retrieval_mode,
      rewritten: res.rewritten_query,
    }
    current.value = res.session
    touchSession(res.session)
  } catch {
    // 请求层已弹过错误提示：移除临时气泡（成功路径已用 res.question 替换掉它，这里只会在失败时命中），
    // 并把问题放回输入框，避免重试时在历史里堆积重复问题
    const idx = messages.value.findIndex((m) => m.id === tempId)
    if (idx >= 0) messages.value.splice(idx, 1)
    if (!draft.value) draft.value = question
  } finally {
    sending.value = false
    scrollToBottom()
  }
}

async function scrollToBottom(): Promise<void> {
  await nextTick()
  const el = scrollRef.value
  if (el) el.scrollTop = el.scrollHeight
}

// ---------------- 引用 ----------------
const citeVisible = ref(false)
const citeList = ref<Citation[]>([])

function openCites(list: Citation[] | null): void {
  citeList.value = list ?? []
  citeVisible.value = true
}

const MODE_LABELS: Record<string, string> = {
  vector: '纯向量',
  hybrid: '向量+关键词',
  hybrid_rerank: '向量+关键词+重排',
}

function modeLabel(mode: string): string {
  return MODE_LABELS[mode] ?? mode
}

function shortDoc(name: string): string {
  return name.replace(/\.(md|txt|pdf)$/i, '')
}

/** 依据按编号排序展示：库里存的是"首次出现顺序"，但用户看清单时希望 1、2、3 顺次排列 */
function sortedCites(list: Citation[] | null): Citation[] {
  return [...(list ?? [])].sort((a, b) => a.no - b.no)
}

onMounted(async () => {
  const [list, ms] = await Promise.all([chatApi.sessions({ page: 1, page_size: 50 }), chatApi.models()])
  sessions.value = list.items
  models.value = ms
  const def = ms.find((m) => m.is_default === 1) ?? ms[0]
  model.value = def?.model_name ?? ''
})
</script>

<template>
  <div class="sd-page chat-page">
    <aside class="sd-card session-pane">
      <div class="pane-head">
        <span class="pane-title">我的会话</span>
        <el-button text size="small" :icon="Plus" @click="newSession">新建</el-button>
      </div>
      <div class="session-list">
        <div v-if="!sessions.length" class="session-empty">
          还没有会话，直接在右侧提问即可；提问后自动创建并保存。
        </div>
        <div
          v-for="s in sessions"
          :key="s.id"
          :class="['session', { active: s.id === current?.id }]"
          @click="openSession(s.id)"
        >
          <div class="session-title">{{ s.title || '新会话' }}</div>
          <div class="session-meta">
            <span>{{ s.message_count }} 条</span>
            <span>{{ formatTime(s.last_message_at || s.create_at) }}</span>
          </div>
          <div class="session-acts">
            <el-button text size="small" @click.stop="renameSession(s)">改名</el-button>
            <el-button text size="small" :icon="Delete" @click.stop="removeSession(s)" />
          </div>
        </div>
      </div>
    </aside>

    <section class="sd-card chat-pane">
      <header class="chat-head">
        <div class="head-main">
          <div class="chat-title">{{ current?.title || '知识问答' }}</div>
          <div class="chat-sub">
            <template v-if="current">
              {{ current.message_count }} 条消息 · 最近 {{ formatTime(current.last_message_at) }}
            </template>
            <template v-else>资料范围内回答，逐句标注出处；资料没写会直接说没有</template>
          </div>
        </div>
        <div class="chat-tools">
          <el-select v-model="model" size="small" class="model-select" placeholder="模型">
            <el-option
              v-for="m in models"
              :key="m.model_name"
              :label="m.display_name"
              :value="m.model_name"
            />
          </el-select>
          <el-tooltip
            content="检索方式：纯向量看语义，加关键词补型号/错误码，再加重排按相关度重排候选"
            placement="bottom"
          >
            <el-select v-model="retrievalMode" size="small" class="mode-select">
              <el-option label="混合+重排" value="hybrid_rerank" />
              <el-option label="向量+关键词" value="hybrid" />
              <el-option label="纯向量" value="vector" />
            </el-select>
          </el-tooltip>
          <el-tooltip content="追问改写：把「那 Mac 呢」补成可独立检索的问句" placement="bottom">
            <el-switch v-model="rewrite" size="small" inline-prompt active-text="改写" inactive-text="原文" />
          </el-tooltip>
          <el-tooltip content="检索片段数：越大覆盖面越广，也越容易带入无关片段" placement="bottom">
            <el-input-number
              v-model="topK"
              size="small"
              :min="1"
              :max="10"
              controls-position="right"
              class="topk-input"
            />
          </el-tooltip>
        </div>
      </header>

      <div ref="scrollRef" v-loading="loadingHistory" class="messages">
        <div v-if="!messages.length" class="welcome">
          <el-icon class="welcome-icon"><ChatDotRound /></el-icon>
          <div class="welcome-title">问点什么？</div>
          <div class="samples">
            <div v-for="q in SAMPLES" :key="q" class="sample" @click="ask(q)">{{ q }}</div>
          </div>
          <div class="welcome-tip">
            回答只依据知识库资料，每个结论后带 [编号] 出处，可点开核对原文片段。
          </div>
        </div>

        <div v-for="m in messages" :key="m.id" :class="['msg', m.role]">
          <div class="bubble">
            <div
              v-if="m.role === 'assistant'"
              class="md-body"
              v-html="renderMarkdown(m.content)"
            />
            <div v-else class="plain-body" v-html="renderPlain(m.content)" />

            <div v-if="m.role === 'assistant' && m.result_status === 'need_input'" class="alert">
              资料未覆盖，未作推测性回答
            </div>
          </div>

          <div v-if="m.role === 'assistant' && retrievalInfo[m.id]" class="retrieval">
            <span class="retrieval-mode">{{ modeLabel(retrievalInfo[m.id].mode) }}</span>
            <span v-if="retrievalInfo[m.id].rewritten" class="retrieval-rewrite">
              追问改写为「{{ retrievalInfo[m.id].rewritten }}」
            </span>
          </div>

          <div v-if="m.note" class="note">{{ m.note }}</div>

          <div v-if="m.role === 'assistant' && m.citations?.length" class="cites">
            <span class="cites-label">依据</span>
            <span class="cite-chip" @click="openCites(m.citations)">
              <span v-for="c in sortedCites(m.citations)" :key="c.no" class="cite-item">
                [{{ c.no }}] {{ shortDoc(c.doc_name) }} #{{ c.chunk_index }}
              </span>
            </span>
          </div>
        </div>

        <div v-if="sending" class="msg assistant">
          <div class="bubble typing">
            <span class="dot" /><span class="dot" /><span class="dot" />
            <span class="typing-text">检索资料并生成回答…</span>
          </div>
        </div>
      </div>

      <footer class="composer">
        <el-input
          v-model="draft"
          type="textarea"
          :rows="2"
          resize="none"
          maxlength="1000"
          show-word-limit
          placeholder="描述你的问题，Enter 发送 / Shift + Enter 换行"
          @keydown.enter.exact.prevent="ask()"
        />
        <el-button type="primary" :loading="sending" :disabled="!draft.trim()" @click="ask()">
          发送
        </el-button>
      </footer>
    </section>

    <el-drawer v-model="citeVisible" title="依据出处" size="520px">
      <div class="cite-list">
        <div v-for="c in citeList" :key="c.no" class="cite-card">
          <div class="cite-head">
            <span class="cite-no">[{{ c.no }}]</span>
            <span class="cite-label">{{ c.label }}</span>
            <span class="cite-score">相似度 {{ c.score.toFixed(2) }}</span>
          </div>
          <div class="cite-excerpt">{{ c.excerpt }}</div>
          <div class="cite-foot">
            可到「知识库管理」按文档名核对第 #{{ c.chunk_index }} 个片段
          </div>
        </div>
        <el-empty v-if="!citeList.length" description="本条回答没有引用" />
      </div>
    </el-drawer>
  </div>
</template>

<style scoped>
.chat-page {
  display: flex;
  gap: var(--sd-gap);
  overflow: hidden;
}

/* ---------------- 左：会话列表 ---------------- */
.session-pane {
  width: 248px;
  flex: none;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.pane-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 14px;
  border-bottom: 1px solid var(--sd-border);
}

.pane-title {
  font-weight: 600;
}

.session-list {
  flex: 1;
  overflow: auto;
  padding: 8px;
}

.session-empty {
  padding: 24px 12px;
  color: var(--sd-text-sub);
  font-size: 13px;
  line-height: 1.7;
}

.session {
  position: relative;
  padding: 10px 12px;
  border-radius: var(--sd-radius);
  cursor: pointer;
  border: 1px solid transparent;
}

.session:hover {
  background: var(--sd-bg);
}

.session.active {
  background: var(--sd-primary-weak);
  border-color: #d3e0fb;
}

.session-title {
  font-size: 13px;
  font-weight: 500;
  line-height: 1.4;
  overflow: hidden;
  display: -webkit-box;
  -webkit-line-clamp: 1;
  -webkit-box-orient: vertical;
}

.session-meta {
  display: flex;
  gap: 8px;
  margin-top: 4px;
  color: var(--sd-text-sub);
  font-size: 12px;
}

.session-acts {
  position: absolute;
  right: 6px;
  top: 6px;
  display: none;
  background: linear-gradient(90deg, transparent, var(--sd-panel) 24%);
  padding-left: 12px;
}

.session:hover .session-acts {
  display: flex;
  align-items: center;
}

/* ---------------- 右：对话 ---------------- */
.chat-pane {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.chat-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 12px 16px;
  border-bottom: 1px solid var(--sd-border);
}

.head-main {
  min-width: 0;
}

.chat-title {
  font-weight: 600;
  font-size: 15px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.chat-sub {
  margin-top: 2px;
  color: var(--sd-text-sub);
  font-size: 12px;
}

.chat-tools {
  display: flex;
  align-items: center;
  gap: 8px;
  flex: none;
}

.model-select {
  width: 176px;
}

.mode-select {
  width: 128px;
}

.topk-input {
  width: 104px;
}

.messages {
  flex: 1;
  overflow: auto;
  padding: 18px 20px;
  background: #fbfcfe;
}

.welcome {
  max-width: 560px;
  margin: 8vh auto 0;
  text-align: center;
}

.welcome-icon {
  font-size: 34px;
  color: var(--sd-primary);
}

.welcome-title {
  margin: 10px 0 16px;
  font-size: 16px;
  font-weight: 600;
}

.samples {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.sample {
  padding: 9px 14px;
  border: 1px solid var(--sd-border);
  border-radius: var(--sd-radius);
  background: var(--sd-panel);
  cursor: pointer;
  font-size: 13px;
  text-align: left;
}

.sample:hover {
  border-color: var(--sd-primary);
  color: var(--sd-primary);
}

.welcome-tip {
  margin-top: 16px;
  color: var(--sd-text-sub);
  font-size: 12px;
  line-height: 1.7;
}

.msg {
  display: flex;
  flex-direction: column;
  margin-bottom: 16px;
}

.msg.user {
  align-items: flex-end;
}

.bubble {
  max-width: 78%;
  padding: 10px 14px;
  border-radius: var(--sd-radius-lg);
  font-size: 13.5px;
  line-height: 1.75;
  word-break: break-word;
}

.msg.user .bubble {
  background: var(--sd-primary);
  color: #fff;
  border-bottom-right-radius: 4px;
}

.msg.assistant .bubble {
  background: var(--sd-panel);
  border: 1px solid var(--sd-border);
  border-bottom-left-radius: 4px;
}

.md-body :deep(p) {
  margin: 0 0 6px;
}

.md-body :deep(p:last-child) {
  margin-bottom: 0;
}

.md-body :deep(ol),
.md-body :deep(ul) {
  margin: 4px 0 6px;
  padding-left: 20px;
}

.md-body :deep(li) {
  margin: 2px 0;
}

.md-body :deep(code) {
  padding: 1px 4px;
  background: #f2f4f8;
  border-radius: 4px;
  font-size: 12.5px;
}

.md-body :deep(.md-h) {
  font-weight: 600;
  margin: 8px 0 4px;
}

.md-body :deep(.cite-no) {
  color: var(--sd-primary);
  font-weight: 600;
  margin: 0 1px;
}

.alert {
  margin-top: 8px;
  padding: 6px 10px;
  border-radius: 6px;
  background: #fff7e8;
  color: #a8681a;
  font-size: 12px;
}

.retrieval {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-top: 6px;
  font-size: 12px;
  color: var(--sd-text-sub);
}

.retrieval-mode {
  padding: 1px 8px;
  border-radius: 10px;
  background: var(--sd-fill-2, #f2f4f7);
  white-space: nowrap;
}

.retrieval-rewrite {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.note {
  margin-top: 6px;
  color: var(--sd-text-sub);
  font-size: 12px;
}

.cites {
  display: flex;
  gap: 8px;
  align-items: flex-start;
  margin-top: 6px;
  max-width: 78%;
}

.cites-label {
  flex: none;
  margin-top: 2px;
  color: var(--sd-text-sub);
  font-size: 12px;
}

.cite-chip {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  cursor: pointer;
}

.cite-item {
  padding: 2px 8px;
  border-radius: 999px;
  background: var(--sd-primary-weak);
  color: var(--sd-primary);
  font-size: 12px;
}

.cite-item:hover {
  background: #dbe7ff;
}

.typing {
  display: flex;
  align-items: center;
  gap: 4px;
}

.typing .dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: #b9c2cf;
  animation: blink 1.2s infinite ease-in-out;
}

.typing .dot:nth-child(2) {
  animation-delay: 0.2s;
}

.typing .dot:nth-child(3) {
  animation-delay: 0.4s;
}

.typing-text {
  margin-left: 6px;
  color: var(--sd-text-sub);
  font-size: 12px;
}

@keyframes blink {
  0%,
  80%,
  100% {
    opacity: 0.3;
  }
  40% {
    opacity: 1;
  }
}

.composer {
  display: flex;
  gap: 10px;
  align-items: flex-end;
  padding: 12px 16px;
  border-top: 1px solid var(--sd-border);
  background: var(--sd-panel);
}

.composer .el-textarea {
  flex: 1;
}

/* ---------------- 引用抽屉 ---------------- */
.cite-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.cite-card {
  border: 1px solid var(--sd-border);
  border-radius: var(--sd-radius);
  padding: 12px;
}

.cite-head {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
}

.cite-no {
  color: var(--sd-primary);
  font-weight: 600;
}

.cite-label {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.cite-score {
  color: var(--sd-text-sub);
  font-size: 12px;
}

.cite-excerpt {
  margin-top: 8px;
  padding: 10px;
  background: var(--sd-bg);
  border-radius: 6px;
  font-size: 12.5px;
  line-height: 1.8;
  white-space: pre-wrap;
  max-height: 220px;
  overflow: auto;
}

.cite-foot {
  margin-top: 8px;
  color: var(--sd-text-sub);
  font-size: 12px;
}
</style>

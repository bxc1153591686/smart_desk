<script setup lang="ts">
import { computed, nextTick, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { ChatDotRound, Delete, Plus } from '@element-plus/icons-vue'

import {
  chatApi,
  type ChatAskPayload,
  type ChatAskResult,
  type ChatMessage,
  type ChatModel,
  type ChatSession,
  type Citation,
  type PromptTemplate,
} from '@/api/chat'
import { formatTime } from '@/utils/format'
import { renderMarkdown, renderPlain } from '@/utils/markdown'
import type { RagModuleState } from '@/api/kb'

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
// 回答模板：只换 system 段的表达约束，检索口径与引用校验不变，同一问题切换可对比语气
const template = ref<PromptTemplate>('standard')
// 流式开关：默认开，现场可关掉对比"逐字显示"与"一次性显示"
const streaming = ref(true)
// GraphRAG 图检索开关：默认开，现场关掉同一问题再问一次，对比"有/无图召回"
const graphOn = ref(true)
// 每次回答的检索信息（方式 + 改写 + 启用模块 + 图证据）：只在本轮渲染，不落库——
// 它是"这次为什么这么答"的诊断信息，不是对话内容
interface RetrievalInfo {
  mode: string
  rewritten: string | null
  modules?: RagModuleState[]
  graph_backend?: string
  /** 最终依据里被图召回命中过的段数（含与向量/BM25 重合的） */
  graph_hits?: number
  /** 其中"只有图召回到"的片段：这才是开关图检索带来的真实增量 */
  graph_only?: number[]
  /** chunk_id → 图证据（几跳、经过哪些实体），用于在依据上解释"为什么捞到它" */
  graph_via?: Record<number, { hops: number; via: string[] }>
}
const retrievalInfo = ref<Record<number, RetrievalInfo>>({})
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
  const answerTempId = tempId - 1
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
    const payload: ChatAskPayload = {
      question,
      session_id: current.value?.id ?? null,
      model: model.value || undefined,
      top_k: topK.value,
      retrieval_mode: retrievalMode.value,
      rewrite: rewrite.value,
      template: template.value,
      graph: graphOn.value,
    }

    if (streaming.value) {
      // 先放一个空气泡，delta 到了就往里追加；done 事件里才换成服务端正式消息（带引用）
      messages.value.push({
        id: answerTempId,
        role: 'assistant',
        content: '',
        citations: null,
        note: null,
        result_status: null,
        exec_id: null,
        token_in: null,
        token_out: null,
        create_at: new Date().toISOString(),
      })
      let gotDone = false
      await chatApi.askStream(
        payload,
        (delta) => {
          const bubble = messages.value.find((m) => m.id === answerTempId)
          if (bubble) bubble.content = (bubble.content || '') + delta
          scrollToBottom()
        },
        (res) => {
          gotDone = true
          const u = messages.value.findIndex((m) => m.id === tempId)
          if (u >= 0) messages.value.splice(u, 1, res.question)
          const a = messages.value.findIndex((m) => m.id === answerTempId)
          if (a >= 0) messages.value.splice(a, 1, res.answer)
          else messages.value.push(res.answer)
          rememberRetrieval(res.answer.id, res)
          current.value = res.session
          touchSession(res.session)
        },
      )
      if (!gotDone) ElMessage.warning('回答传输中断，已显示的内容可能不完整')
    } else {
      const res = await chatApi.ask(payload)
      const u = messages.value.findIndex((m) => m.id === tempId)
      if (u >= 0) messages.value.splice(u, 1, res.question)
      messages.value.push(res.answer)
      rememberRetrieval(res.answer.id, res)
      current.value = res.session
      touchSession(res.session)
    }
  } catch {
    // 请求层已弹过错误提示：移除临时气泡，并把问题放回输入框，避免重试时堆积重复问题
    const u = messages.value.findIndex((m) => m.id === tempId)
    if (u >= 0) messages.value.splice(u, 1)
    const a = messages.value.findIndex((m) => m.id === answerTempId)
    if (a >= 0) messages.value.splice(a, 1)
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
  // 会话状态类提问（"上一个问题是什么"）不检索，直接读历史：标签要如实区分
  conversation: '对话上下文',
}

function modeLabel(mode: string): string {
  return MODE_LABELS[mode] ?? mode
}

/** 记下本轮检索口径：图命中数、图独有的片段、以及每段的图证据（几跳、经过哪些实体） */
function rememberRetrieval(answerId: number, res: ChatAskResult): void {
  const hits = res.hits ?? []
  const graphOnly: number[] = []
  const graphVia: Record<number, { hops: number; via: string[] }> = {}
  for (const h of hits) {
    if (!h.graph_hops) continue
    graphVia[h.chunk_id] = { hops: h.graph_hops, via: h.graph_via ?? [] }
    // matched_by 只有 graph 一条 → 向量和 BM25 都没捞到，是图真正补进来的
    if (h.matched_by?.length === 1 && h.matched_by[0] === 'graph') graphOnly.push(h.chunk_id)
  }
  retrievalInfo.value[answerId] = {
    mode: res.retrieval_mode,
    rewritten: res.rewritten_query,
    modules: res.modules,
    graph_backend: res.graph_backend,
    graph_hits: Object.keys(graphVia).length,
    graph_only: graphOnly,
    graph_via: graphVia,
  }
}

/**
 * 图检索这一路的实情，直接写在回答下面。
 * 存在的意义是回答"我开关了图检索，结果怎么一模一样"：多数问题的图召回与向量/BM25
 * 命中的是同一批片段，排序不变、答案自然不变——这不是没生效，而是没有增量。
 */
function graphText(info: RetrievalInfo): string | null {
  const backend = info.graph_backend
  if (!backend || backend === 'off') return null
  const name = backend === 'neo4j' ? 'Neo4j' : '内存图'
  const hits = info.graph_hits ?? 0
  const injected = info.graph_only?.length ?? 0
  if (!hits) return `${name} · 未命中`
  if (!injected) return `${name} · 图 ${hits} 段（与主召回重合）`
  return `${name} · 图 ${hits} 段，补入 ${injected} 段`
}

function isGraphOnly(msgId: number, chunkId: number): boolean {
  return (retrievalInfo.value[msgId]?.graph_only ?? []).includes(chunkId)
}

/** 依据片段上的悬停说明：这条是图从哪个实体走几跳捞到的，验证"为什么它算相关" */
function graphViaText(msgId: number, chunkId: number): string {
  const info = retrievalInfo.value[msgId]?.graph_via?.[chunkId]
  if (!info) return ''
  const via = info.via.filter((v) => !v.includes('→')).slice(0, 3)
  const passing = info.via.find((v) => v.includes('→'))
  const parts = [`图检索补入（${info.hops} 跳）`]
  if (via.length) parts.push(`命中实体：${via.join('、')}`)
  if (passing) parts.push(`路径：${passing}`)
  return parts.join('\n')
}

// 最新一条回答的模块清单：随每次提问更新，切换开关后再问会立刻反映本次实际策略
const latestModules = computed<RagModuleState[]>(() => {
  const answer = [...messages.value].reverse().find((m) => m.role === 'assistant')
  if (!answer) return []
  return retrievalInfo.value[answer.id]?.modules ?? []
})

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
        <el-tooltip content="新建会话：上下文记忆清零" placement="bottom">
          <el-button text size="small" :icon="Plus" @click="newSession">新建</el-button>
        </el-tooltip>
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
              {{ current.message_count }} 条消息 · 最近 {{ formatTime(current.last_message_at) }} ·
              本会话内持续记忆，新建会话即清零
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
          <el-tooltip
            content="回答模板：标准详解给结论+完整步骤；精简速答一句话+最多3步。同一问题切换后可对比语气"
            placement="bottom"
          >
            <el-select v-model="template" size="small" class="template-select">
              <el-option label="标准详解" value="standard" />
              <el-option label="精简速答" value="concise" />
            </el-select>
          </el-tooltip>
          <el-tooltip
            content="流式输出：边生成边显示；关掉则等完整回答一次显示，可现场对比两种体验"
            placement="bottom"
          >
            <el-switch
              v-model="streaming"
              size="small"
              inline-prompt
              active-text="流式"
              inactive-text="整体"
            />
          </el-tooltip>
          <el-tooltip
            content="GraphRAG 图检索：沿知识共现图 1~2 跳召回片段。与向量/关键词命中重合时答案不会变（诊断条会标「重合」）；图真正补入的片段在「依据」里带 ↳ 标记"
            placement="bottom"
          >
            <el-switch
              v-model="graphOn"
              size="small"
              inline-prompt
              active-text="图检索"
              inactive-text="关图"
            />
          </el-tooltip>
        </div>
      </header>

      <div v-if="latestModules.length" class="module-strip">
        <div class="module-strip-inner">
          <span class="module-strip-title">本次启用模块</span>
          <el-tooltip
            v-for="mod in latestModules"
            :key="mod.key"
            :content="`${mod.stage} · ${mod.detail}`"
            placement="bottom"
          >
            <span class="module-chip" :class="mod.enabled ? 'on' : 'off'">
              <span class="module-dot" />{{ mod.name }}
            </span>
          </el-tooltip>
        </div>
      </div>

      <div ref="scrollRef" v-loading="loadingHistory" class="messages">
        <div class="messages-inner">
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
              <el-tooltip
                v-if="graphText(retrievalInfo[m.id])"
                :content="
                  '图检索沿「实体共现图」走 1~2 跳召回片段；补入 = 向量与关键词都没捞到、只有图找到的片段'
                "
                placement="top"
              >
                <span class="retrieval-graph">{{ graphText(retrievalInfo[m.id]) }}</span>
              </el-tooltip>
              <span v-if="retrievalInfo[m.id].rewritten" class="retrieval-rewrite">
                追问改写为「{{ retrievalInfo[m.id].rewritten }}」
              </span>
            </div>

            <div v-if="m.note" class="note">{{ m.note }}</div>

            <div v-if="m.role === 'assistant' && m.citations?.length" class="cites">
              <span class="cites-label">依据</span>
              <span class="cite-chip" @click="openCites(m.citations)">
                <span
                  v-for="c in sortedCites(m.citations)"
                  :key="c.no"
                  :class="['cite-item', { 'cite-graph': isGraphOnly(m.id, c.chunk_id) }]"
                  :title="graphViaText(m.id, c.chunk_id)"
                >
                  <span v-if="isGraphOnly(m.id, c.chunk_id)" class="cite-graph-mark">↳</span>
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
      </div>

      <footer class="composer">
        <div class="composer-inner">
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
        </div>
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
  /* 对话正文的最大宽度：宽屏（2K/超宽屏）上不再无限拉伸，一行维持在 30 字上下，
     提问气泡和回答卡片也不会被推到窗口两端而显得不成一组 */
  --sd-chat-w: 960px;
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
  flex-wrap: wrap;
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
  flex-wrap: wrap;
  justify-content: flex-end;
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

.template-select {
  width: 116px;
}

/* 本次启用模块清单：让 ModularRAG 的实际装配在页面显式可见 */
.module-strip {
  padding: 8px 20px;
  border-bottom: 1px solid var(--sd-border);
  background: #f7f9fc;
}
/* 宽屏时与对话正文同宽居中：整行底色仍然通栏，内容不跟着拉到窗口两端 */
.module-strip-inner {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  max-width: var(--sd-chat-w);
  margin: 0 auto;
}
.module-strip-title {
  font-size: 11px;
  color: var(--sd-text-sub);
  margin-right: 2px;
}
.module-chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 8px;
  border-radius: 10px;
  font-size: 11px;
  line-height: 18px;
  cursor: default;
}
.module-chip.on {
  background: #eaf5ee;
  color: #237a45;
}
.module-chip.off {
  background: #f0f1f3;
  color: #9aa0aa;
  text-decoration: line-through;
}
.module-dot {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: currentcolor;
}

.messages {
  flex: 1;
  overflow: auto;
  padding: 18px 20px;
  background: #fbfcfe;
}

.messages-inner {
  max-width: var(--sd-chat-w);
  margin: 0 auto;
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

.retrieval-graph {
  padding: 1px 8px;
  border-radius: 10px;
  background: #eef3ff;
  color: #3b62b5;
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

/* 图检索补入的片段：主召回（向量+BM25）没找到、只有图沿共现边捞到的，标出来才看得见增量 */
.cite-item.cite-graph {
  background: #eef3ff;
  color: #3b62b5;
  box-shadow: inset 0 0 0 1px #c9d8f5;
}

.cite-graph-mark {
  margin-right: 1px;
  font-weight: 600;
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
  padding: 12px 20px;
  border-top: 1px solid var(--sd-border);
  background: var(--sd-panel);
}

.composer-inner {
  display: flex;
  align-items: flex-end;
  gap: 10px;
  max-width: var(--sd-chat-w);
  margin: 0 auto;
}

.composer-inner .el-textarea {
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

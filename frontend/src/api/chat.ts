import { request } from './request'
import { getAccessToken } from '@/utils/auth'
import type { KbSearchHit, RagModuleState } from './kb'
import type { PageResult } from './types'

export interface ChatSession {
  id: number
  title: string | null
  agent_id: string | null
  model: string | null
  message_count: number
  last_message_at: string | null
  create_at: string
}

export interface Citation {
  no: number
  chunk_id: number
  document_id: number
  doc_name: string
  chunk_index: number
  page_no: number | null
  score: number
  /** 「文档名 第2页 #3」——与知识库检索结果里的 citation 同一口径，可直接对照 */
  label: string
  excerpt: string
}

export interface ChatMessage {
  id: number
  role: string
  content: string | null
  citations: Citation[] | null
  note: string | null
  result_status: string | null
  exec_id: number | null
  token_in: number | null
  token_out: number | null
  create_at: string
}

export interface ChatHistory {
  session: ChatSession
  items: ChatMessage[]
  total: number
  page: number
  page_size: number
}

export interface ChatAskResult {
  session: ChatSession
  question: ChatMessage
  answer: ChatMessage
  hits: KbSearchHit[]
  insufficient: boolean
  grounded: boolean
  /** 本次实际使用的检索方式：vector / hybrid / hybrid_rerank */
  retrieval_mode: string
  /** 多轮追问改写出的独立问句；null 表示未改写或改写失败 */
  rewritten_query: string | null
  queries: string[]
  /** 本次启用的 RAG 模块清单（ModularRAG 策略展示） */
  modules: RagModuleState[]
  /** 图检索后端：neo4j / memory / off */
  graph_backend: string
  note: string | null
  took_ms: number
  model: string | null
}

export type RetrievalMode = 'vector' | 'hybrid' | 'hybrid_rerank'
export type PromptTemplate = 'standard' | 'concise'

export interface ChatAskPayload {
  question: string
  session_id?: number | null
  model?: string
  top_k?: number
  retrieval_mode?: RetrievalMode
  rewrite?: boolean
  template?: PromptTemplate
  /** 是否启用 GraphRAG 图检索；不传用配置默认 */
  graph?: boolean
}

export interface ChatModel {
  model_name: string
  display_name: string
  provider: string
  is_default: number
}

export const chatApi = {
  sessions: (params: { page?: number; page_size?: number }) =>
    request<PageResult<ChatSession>>({ url: '/chat/sessions', params }),

  createSession: (title?: string) =>
    request<ChatSession>({ url: '/chat/sessions', method: 'post', data: { title } }),

  rename: (id: number, title: string) =>
    request<ChatSession>({ url: `/chat/sessions/${id}`, method: 'patch', data: { title } }),

  remove: (id: number) => request<null>({ url: `/chat/sessions/${id}`, method: 'delete' }),

  messages: (id: number, params: { page?: number; page_size?: number }) =>
    request<ChatHistory>({ url: `/chat/sessions/${id}/messages`, params }),

  /** 检索 + 生成一次要 5~20 秒，默认 15s 会把正常回答误判成超时 */
  ask: (data: ChatAskPayload) =>
    request<ChatAskResult>({ url: '/chat/ask', method: 'post', data, timeout: 180000 }),

  /**
   * 流式提问：走 fetch 而不是 axios，因为要边读边解析 SSE。
   * done 事件带完整结果（含引用/会话），前端用它替换累积中的临时气泡。
   */
  askStream: async (
    data: ChatAskPayload,
    onDelta: (text: string) => void,
    onDone: (result: ChatAskResult) => void,
  ): Promise<void> => {
    const resp = await fetch('/api/v1/chat/ask/stream', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${getAccessToken() ?? ''}`,
      },
      body: JSON.stringify(data),
    })
    if (!resp.ok || !resp.body) {
      let msg = '流式请求失败'
      try {
        const body = await resp.json()
        msg = body.msg || msg
      } catch {
        // 非 JSON 错误体：保留默认提示，不把原始响应透给用户
      }
      throw new Error(msg)
    }

    const reader = resp.body.getReader()
    const decoder = new TextDecoder('utf-8')
    let buffer = ''
    const handleEvent = (chunk: string): void => {
      const line = chunk.split('\n').find((l) => l.startsWith('data:'))
      if (!line) return
      let evt: { type: string; text?: string; data?: ChatAskResult; message?: string }
      try {
        evt = JSON.parse(line.slice(5).trim())
      } catch {
        return // 半个包/心跳注释：跳过，不能让一条坏包打断整轮回答
      }
      if (evt.type === 'delta' && evt.text) onDelta(evt.text)
      else if (evt.type === 'done' && evt.data) onDone(evt.data)
      else if (evt.type === 'error') throw new Error(evt.message || '生成失败')
    }

    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      const events = buffer.split('\n\n')
      buffer = events.pop() ?? ''
      events.forEach(handleEvent)
    }
    if (buffer.trim()) handleEvent(buffer)
  },

  models: () => request<ChatModel[]>({ url: '/chat/models' }),
}

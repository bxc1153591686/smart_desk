import { request } from './request'
import type { KbSearchHit } from './kb'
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
  note: string | null
  took_ms: number
  model: string | null
}

export type RetrievalMode = 'vector' | 'hybrid' | 'hybrid_rerank'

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
  ask: (data: {
    question: string
    session_id?: number | null
    model?: string
    top_k?: number
    retrieval_mode?: RetrievalMode
    rewrite?: boolean
  }) =>
    request<ChatAskResult>({ url: '/chat/ask', method: 'post', data, timeout: 180000 }),

  models: () => request<ChatModel[]>({ url: '/chat/models' }),
}

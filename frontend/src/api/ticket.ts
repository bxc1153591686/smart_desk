import { request } from './request'
import type { PageResult } from './types'

export interface TicketItem {
  id: number
  ticket_no: string
  title: string
  description: string | null
  group_code: string
  group_name: string
  status: string
  is_permission: number
  is_redirected: number
  is_returned: number
  batch_id: number | null
  assignee_id: number | null
  assignee_name: string | null
  reporter_id: number | null
  reporter_name: string | null
  reporter_campus: string | null
  create_at: string
  closed_at: string | null
}

export interface TicketEvent {
  id: number
  action: string
  operator_name: string | null
  summary: string | null
  payload: Record<string, unknown> | null
  create_at: string
}

export interface TicketDetail extends TicketItem {
  events: TicketEvent[]
}

export interface Candidate {
  group_code: string
  group_name: string
  score: number
  hits: string[]
}

export interface HistoryItem {
  id: number
  ticket_no: string
  title: string
  group_code: string
  closed_at: string | null
  reply_excerpt: string | null
}

export interface ReplySuggestion {
  draft: string
  citations: Array<{
    no: number
    doc_name: string
    label: string
    excerpt: string
    score: number
  }>
  grounded: boolean
  insufficient: boolean
  note: string | null
  trace_url: string | null
}

export interface RecommendResult {
  ticket_id: number
  group_code: string | null
  group_name: string | null
  confidence: number
  candidates: Candidate[]
  is_permission: boolean
  force_second_line: boolean
  reason: string
  history: HistoryItem[]
}

export interface BatchItem {
  id: number
  batch_no: string
  source_sig: string
  group_code: string
  group_name: string
  campus: string | null
  window_start: string
  window_end: string
  ticket_count: number
  status: string
  confirmed_by: number | null
  confirmed_at: string | null
  note: string | null
}

export interface TicketStats {
  pending: number
  permission_pending: number
  candidate_batches: number
  reviewing: number
}

export interface TicketImportError {
  row: number
  reason: string
}

export interface TicketImportCheck {
  total: number
  duplicates: { row: number; title: string; ticket_no: string }[]
}

export interface TicketImportResult {
  total: number
  created: number
  failed: number
  errors: TicketImportError[]
  ticket_nos: string[]
  skipped_ticket_nos?: string[]
}

export interface Assignee {
  id: number
  name: string
  role_code: string
  role_name: string
  expert_group: string | null
}

export interface TicketQuery {
  page?: number
  page_size?: number
  status?: string
  group_code?: string
  keyword?: string
  is_permission?: number
  campus?: string
  batch_id?: number
  assignee_id?: number
  redirected?: number
  date_from?: string
  date_to?: string
}

export interface RedirectParams {
  reason: string
  suggest_group_code?: string
  suggest_assignee_id?: number
  /** 权限类转派：必须是账号权限组二线。普通单走退回，不用该字段。 */
  transferee_id?: number
}

export const ticketApi = {
  list: (params: TicketQuery) => request<PageResult<TicketItem>>({ url: '/tickets', params }),

  stats: () => request<TicketStats>({ url: '/tickets/stats' }),

  assignees: (roleCode?: string, groupCode?: string) =>
    request<Assignee[]>({
      url: '/tickets/assignees',
      params: { role_code: roleCode, group_code: groupCode },
    }),

  detail: (id: number) => request<TicketDetail>({ url: `/tickets/${id}` }),
  historyReplies: (id: number) => request<HistoryItem[]>({ url: `/tickets/${id}/history-replies` }),
  suggestReply: (id: number) =>
    request<ReplySuggestion>({
      url: `/tickets/${id}/suggest-reply`,
      method: 'post',
      // AI 草稿要走 RAG 检索 + 大模型生成，后端 llm_timeout=60s；
      // 全局 15s 会在模型慢时误报 timeout，这里单独放宽到 90s。
      timeout: 90_000,
    }),

  create: (data: { title: string; description?: string; reporter_campus?: string; group_code?: string }) =>
    request<TicketItem>({ url: '/tickets', method: 'post', data }),

  recommend: (id: number) => request<RecommendResult>({ url: `/tickets/${id}/recommend`, method: 'post' }),

  adopt: (id: number, data: { assignee_id: number; group_code?: string; action?: 'adopt' | 'reassign'; note?: string }) =>
    request<TicketItem>({ url: `/tickets/${id}/adopt`, method: 'post', data }),

  start: (id: number) => request<TicketItem>({ url: `/tickets/${id}/start`, method: 'post' }),

  reply: (id: number, content: string) =>
    request<TicketItem>({ url: `/tickets/${id}/reply`, method: 'post', data: { content } }),

  redirect: (id: number, data: RedirectParams) =>
    request<TicketItem>({ url: `/tickets/${id}/redirect`, method: 'post', data }),

  confirm: (id: number, data: { effective: boolean; reason?: string; note?: string; faq_candidate?: boolean }) =>
    request<TicketItem>({ url: `/tickets/${id}/confirm`, method: 'post', data }),

  checkImport: (file: File) => {
    const form = new FormData()
    form.append('file', file)
    return request<TicketImportCheck>({ url: '/tickets/import/check', method: 'post', data: form })
  },

  importTickets: (file: File) => {
    const form = new FormData()
    form.append('file', file)
    return request<TicketImportResult>({ url: '/tickets/import', method: 'post', data: form })
  },

  downloadTemplate: () =>
    request<Blob>({ url: '/tickets/import/template', responseType: 'blob' }),

  batches: (status?: string) => request<BatchItem[]>({ url: '/tickets/batches', params: { status } }),

  scanBatches: () => request<BatchItem[]>({ url: '/tickets/batches/scan', method: 'post' }),

  confirmBatch: (data: { batch_id: number; action: 'confirm' | 'dismiss'; assignee_id?: number; note?: string }) =>
    request<BatchItem>({ url: '/tickets/batches/confirm', method: 'post', data }),
}

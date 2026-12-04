import { request } from './request'
import type { PageResult } from './types'

/** 数据底稿：与后端 runtime._langgraph 产出的 findings 结构一一对应 */
export interface WeeklyFindings {
  window_days?: number
  period?: { start: string; end: string }
  created?: number
  closed?: number
  close_rate?: number
  duration_hours?: { avg?: number; median?: number; max?: number }
  pending_confirm?: number
  permission?: { count?: number; rate?: number }
  by_group?: Record<string, number>
  by_status?: Record<string, number>
  misrouted?: Record<string, number>
  misrouted_detail?: {
    title: string
    from_group: string
    to_group: string
    keywords: string[]
    confidence: number
    status: string
  }[]
  misrouted_total?: number
  misrouted_rate?: number
  faq?: { proposed?: number; effective?: number }
  snapshot?: { total?: number | null }
}

export type ReportStatus = 'generating' | 'success' | 'need_input' | 'fail'

export interface WeeklyReportItem {
  id: number
  days: number
  period_start: string
  period_end: string
  status: ReportStatus
  note: string | null
  model: string | null
  cost_ms: number | null
  generated_by_name: string | null
  create_at: string
}

export interface WeeklyReport extends WeeklyReportItem {
  content: string | null
  findings: WeeklyFindings | null
  exec_id: number | null
}

export const reportApi = {
  /** 生成：立即返回 generating，随后轮询 detail */
  generate: (days: number) =>
    request<WeeklyReport>({ url: '/reports', method: 'post', params: { days } }),
  list: (params: { page: number; page_size: number }) =>
    request<PageResult<WeeklyReportItem>>({ url: '/reports', params }),
  /** 轮询用的详情请求：silent 不弹全局红条，短超时避免偶发抖动卡住整个轮询。 */
  detail: (id: number, silent = false) =>
    request<WeeklyReport>({
      url: `/reports/${id}`,
      timeout: silent ? 8000 : 15000,
      silent,
    }),
}

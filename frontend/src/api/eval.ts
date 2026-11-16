import { request } from './request'
import type { PageResult } from './types'

export interface EvalCase {
  id: number
  question: string
  expected_hit: string | null
  min_chunks: number
  min_docs: number
  category: string | null
  enabled: number
  create_at: string
  last_hit_chunks: number | null
  last_hit_docs: number | null
  last_manual_judge: string | null
  last_run_at: string | null
}

export interface EvalRunItem {
  run_id: number
  case_id: number
  question: string
  category: string | null
  expected_hit: string | null
  min_chunks: number
  min_docs: number
  hit_chunks: number
  hit_docs: number
  passed: boolean
  insufficient: boolean
  grounded: boolean
  answer: string | null
  citations: { no: number; label: string; score: number; excerpt: string }[] | null
  manual_judge: string
  cost_ms: number | null
  model: string | null
  note: string | null
  error: string | null
}

export interface EvalRun {
  run_name: string
  total: number
  passed: number
  hit_rate: number
  grounded_rate: number
  no_answer_rate: number
  top_k: number
  min_score: number
  model: string | null
  took_ms: number
  items: EvalRunItem[]
}

export interface EvalStats {
  cases: number
  enabled: number
  runs: number
  last_run_name: string | null
  last_run_at: string | null
  last_hit_rate: number | null
  last_grounded_rate: number | null
  top_k: number
  min_score: number
  model: string | null
}

export interface EvalCasePayload {
  question: string
  expected_hit?: string | null
  min_chunks: number
  min_docs: number
  category?: string | null
  enabled: number
}

export const evalApi = {
  stats: () => request<EvalStats>({ url: '/eval/stats' }),

  cases: (params: {
    page?: number
    page_size?: number
    keyword?: string
    category?: string
    enabled?: number
  }) => request<PageResult<EvalCase>>({ url: '/eval/cases', params }),

  create: (data: EvalCasePayload) =>
    request<EvalCase>({ url: '/eval/cases', method: 'post', data }),

  update: (id: number, data: EvalCasePayload) =>
    request<EvalCase>({ url: `/eval/cases/${id}`, method: 'put', data }),

  remove: (id: number) => request<null>({ url: `/eval/cases/${id}`, method: 'delete' }),

  /** 10 条用例串行跑约 30~90 秒（避开模型限流），超时要放宽 */
  run: (data: { case_ids?: number[]; run_name?: string }) =>
    request<EvalRun>({ url: '/eval/run', method: 'post', data, timeout: 600000 }),

  runDetail: (runName: string) =>
    request<EvalRun>({ url: `/eval/runs/${encodeURIComponent(runName)}` }),

  judge: (runId: number, manual_judge: 'pass' | 'fail') =>
    request<EvalRun>({ url: `/eval/runs/${runId}/judge`, method: 'post', data: { manual_judge } }),
}

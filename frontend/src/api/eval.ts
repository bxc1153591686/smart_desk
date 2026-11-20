import { request } from './request'
import type { PageResult } from './types'

export interface EvalCase {
  id: number
  question: string
  expected_hit: string | null
  /** 预期排序第一的文档名（子串匹配）；填了才统计首位命中率 */
  expected_doc: string | null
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
  /** 排序第一的片段是否来自预期文档 */
  top1_hit: boolean
  /** 本次是否计算了首位命中：false 表示用例当时没填预期文档 */
  top1_eval: boolean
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
  /** 该批没有填预期文档的用例时为 null（页面显示 —），不是 0% */
  top1_rate: number | null
  top_k: number
  min_score: number
  retrieval_mode: string | null
  expand_query: boolean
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
  last_top1_rate: number | null
  top_k: number
  min_score: number
  retrieval_mode: string | null
  model: string | null
}

export interface EvalCasePayload {
  question: string
  expected_hit?: string | null
  expected_doc?: string | null
  min_chunks: number
  min_docs: number
  category?: string | null
  enabled: number
}

export interface EvalRunInfo {
  run_name: string
  create_at: string
  total: number
  passed: number
  hit_rate: number
  grounded_rate: number
  no_answer_rate: number
  /** 该批没有填预期文档的用例时为 null（页面显示 —），不是 0% */
  top1_rate: number | null
  top_k: number
  min_score: number
  retrieval_mode: string | null
  expand_query: boolean
  model: string | null
  avg_cost_ms: number | null
}

export interface EvalCompareCell {
  run_name: string
  hit_chunks: number
  hit_docs: number
  top1_hit: boolean
  top1_eval: boolean
  passed: boolean
  insufficient: boolean
  grounded: boolean
  cost_ms: number | null
}

export interface EvalCompareRow {
  case_id: number
  question: string
  category: string | null
  min_chunks: number
  min_docs: number
  expected_doc: string | null
  cells: EvalCompareCell[]
}

export interface EvalCompare {
  runs: EvalRunInfo[]
  rows: EvalCompareRow[]
}

export interface EvalRunPayload {
  case_ids?: number[]
  run_name?: string
  top_k?: number
  min_score?: number
  retrieval_mode?: 'vector' | 'hybrid' | 'hybrid_rerank'
  expand_query?: boolean
}

/** 下载评估 CSV：blob 走统一请求层拿 token，浏览器侧造一个临时 <a> 触发保存 */
export async function downloadEvalCsv(runName: string): Promise<void> {
  const blob = await evalApi.exportCsv(runName)
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `eval_${runName.replace(/[^\w\u4e00-\u9fa5-]+/g, '_')}.csv`
  document.body.appendChild(a)
  a.click()
  a.remove()
  URL.revokeObjectURL(url)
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
  run: (data: EvalRunPayload) =>
    request<EvalRun>({ url: '/eval/run', method: 'post', data, timeout: 600000 }),

  /** 导出一次运行的评估结果：口径随行落库，CSV 可直接贴进答辩材料 */
  exportCsv: (runName: string) =>
    request<Blob>({
      url: `/eval/runs/${encodeURIComponent(runName)}/export`,
      responseType: 'blob',
      timeout: 60000,
    }),

  runDetail: (runName: string) =>
    request<EvalRun>({ url: `/eval/runs/${encodeURIComponent(runName)}` }),

  /** 最近运行批次：参数对比的候选来源 */
  runs: (limit = 20) => request<EvalRunInfo[]>({ url: '/eval/runs', params: { limit } }),

  /** 至少两批才能对比：逐条对齐，看换参数后哪条变好/变坏 */
  compare: (names: string[]) =>
    // indexes: null 让数组序列化成 names=a&names=b（axios 默认会加 []，FastAPI 不认）
    request<EvalCompare>({
      url: '/eval/compare',
      params: { names },
      paramsSerializer: { indexes: null },
    }),

  judge: (runId: number, manual_judge: 'pass' | 'fail') =>
    request<EvalRun>({ url: `/eval/runs/${runId}/judge`, method: 'post', data: { manual_judge } }),
}

import { request } from './request'
import type { PageResult } from './types'

export interface FaqCandidate {
  id: number
  title: string
  content: string
  source_event_ids: number[] | null
  status: string
  proposer_id: number | null
  proposer_name: string | null
  reviewer_id: number | null
  reviewer_name: string | null
  reviewed_at: string | null
  review_remark: string | null
  create_at: string
}

export interface FaqVersion {
  id: number
  doc_key: string
  version_no: number
  candidate_id: number | null
  title: string
  content: string
  effective_at: string | null
  created_by: number | null
  created_by_name: string | null
  create_at: string
}

export interface FaqEntry {
  doc_key: string
  latest_version: number
  title: string
  content: string
  source: 'manual' | 'ticket'
  effective_at: string | null
  create_at: string
}

export interface FaqVersionDiff {
  doc_key: string
  base_version: number
  target_version: number
  diff: string[]
}

export const faqApi = {
  candidates: (params: { page?: number; page_size?: number; status?: string; keyword?: string }) =>
    request<PageResult<FaqCandidate>>({ url: '/faq/candidates', params }),

  candidate: (id: number) => request<FaqCandidate>({ url: `/faq/candidates/${id}` }),

  propose: (data: { title: string; content: string; source_event_ids?: number[] }) =>
    request<FaqCandidate>({ url: '/faq/candidates', method: 'post', data }),

  confirm: (id: number, data: { title: string; content: string; doc_key?: string; remark?: string }) =>
    request<FaqVersion>({ url: `/faq/candidates/${id}/confirm`, method: 'post', data }),

  reject: (id: number, remark: string) =>
    request<FaqCandidate>({ url: `/faq/candidates/${id}/reject`, method: 'post', data: { remark } }),

  entries: (params: { page?: number; page_size?: number; keyword?: string }) =>
    request<PageResult<FaqEntry>>({ url: '/faq/entries', params }),

  createEntry: (data: { title: string; content: string }) =>
    request<FaqEntry>({ url: '/faq/entries', method: 'post', data }),

  updateEntry: (docKey: string, data: { title: string; content: string }) =>
    request<FaqEntry>({ url: `/faq/entries/${encodeURIComponent(docKey)}`, method: 'put', data }),

  deleteEntry: (docKey: string) =>
    request<number>({ url: `/faq/entries/${encodeURIComponent(docKey)}`, method: 'delete' }),

  versions: (docKey: string) =>
    request<FaqVersion[]>({ url: '/faq/versions', params: { doc_key: docKey } }),

  compare: (docKey: string, base: number, target: number) =>
    request<FaqVersionDiff>({
      url: '/faq/versions/compare',
      params: { doc_key: docKey, base, target },
    }),
}

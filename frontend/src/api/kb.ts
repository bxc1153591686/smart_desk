import { request } from './request'
import type { PageResult } from './types'

export interface KbDocument {
  id: number
  doc_name: string
  file_type: string
  file_size: number | null
  chunk_count: number
  chunk_size: number | null
  chunk_overlap: number | null
  status: string
  remark: string | null
  owner_name: string | null
  create_at: string
}

export interface KbNameCheck {
  doc_name: string
  exists: boolean
  document_id: number | null
  status: string | null
}

export interface KbChunk {
  id: number
  chunk_index: number
  content: string
  page_no: number | null
  char_start: number | null
  char_end: number | null
  token_count: number | null
}

export interface KbChunks {
  document: KbDocument
  chunk_size: number
  chunk_overlap: number
  items: KbChunk[]
  total: number
  page: number
  page_size: number
}

export interface KbSearchHit {
  chunk_id: number
  document_id: number
  doc_name: string
  chunk_index: number
  page_no: number | null
  score: number
  content: string
  citation: string
  matched_by?: string[]
  graph_score?: number | null
  graph_hops?: number | null
  graph_via?: string[]
}

export interface RagModuleState {
  key: string
  name: string
  stage: string
  enabled: boolean
  detail: string
}

export interface KbSearchResult {
  query: string
  top_k: number
  hits: KbSearchHit[]
  took_ms: number
  embedding: string
  note: string | null
  graph_backend?: string
  modules?: RagModuleState[]
}

export interface KbStats {
  documents: number
  ready: number
  failed: number
  chunks: number
  vectors: number
  collection: string
  embedding: string
}

export const kbApi = {
  stats: () => request<KbStats>({ url: '/kb/stats' }),

  documents: (params: { page?: number; page_size?: number; status?: string; keyword?: string }) =>
    request<PageResult<KbDocument>>({ url: '/kb/documents', params }),

  checkNames: (names: string[]) =>
    request<KbNameCheck[]>({ url: '/kb/documents/check-names', method: 'post', data: names }),

  /** 上传走 multipart：不能设 Content-Type，交给浏览器补 boundary */
  upload: (file: File, remark?: string) => {
    const form = new FormData()
    form.append('file', file)
    if (remark) form.append('remark', remark)
    return request<KbDocument>({
      url: '/kb/documents',
      method: 'post',
      data: form,
      timeout: 120000, // 解析+向量化比普通请求慢，默认 15s 会误判超时
    })
  },

  chunks: (id: number, params: { page?: number; page_size?: number }) =>
    request<KbChunks>({ url: `/kb/documents/${id}/chunks`, params }),

  reindex: (id: number, data: { chunk_size?: number; chunk_overlap?: number }) =>
    request<KbDocument>({ url: `/kb/documents/${id}/reindex`, method: 'post', data, timeout: 120000 }),

  remove: (id: number) => request<null>({ url: `/kb/documents/${id}`, method: 'delete' }),

  search: (q: string, top_k = 5) =>
    request<KbSearchResult>({ url: '/kb/search', params: { q, top_k } }),
}

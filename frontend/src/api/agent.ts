import { request } from './request'
import type { PageResult } from './types'

export interface ModelItem {
  id: number
  provider: string
  model_name: string
  display_name: string
  base_url: string | null
  api_key_env: string | null
  /** 环境变量里有没有值；密钥本体永远不回前端 */
  api_key_ready: boolean
  is_default: number
  enabled: number
  extra: Record<string, unknown> | null
  create_at: string
}

export interface ModelForm {
  provider: string
  model_name: string
  display_name: string
  base_url?: string | null
  api_key_env?: string | null
  is_default: number
  enabled: number
  extra?: Record<string, unknown> | null
}

export interface ModelTest {
  ok: boolean
  provider: string
  model_name: string
  cost_ms: number
  message: string
}

export interface AgentTool {
  name: string
  label: string
  permission: string
  readonly: boolean
  deploy: string
  deploy_label: string
  description: string
  params: { name: string; type: string; required: boolean; desc: string }[]
}

export interface AgentItem {
  agent_id: string
  name: string
  arch: string
  arch_label: string
  goal: string
  scenario: string
  tools: AgentTool[]
  skills: string[]
  confirm_points: string[]
  flow: string[]
  enabled: number
  system_prompt: string
  /** true 表示用的是代码里的默认提示词，不是运营配过的 */
  prompt_is_default: boolean
  model: string | null
  temperature: number | null
  updated_by: number | null
  update_at: string | null
}

export interface SpanItem {
  name: string
  kind: string
  cost_ms: number
  status: string
  detail: string | null
  start_ms: number
}

export interface AgentRunResult {
  agent_id: string
  agent_name: string
  answer: string
  result_status: string
  note: string | null
  model: string
  provider: string
  token_in: number
  token_out: number
  cost_ms: number
  tool_calls: number
  steps: number
  plan: string[]
  skill: string | null
  confidence: number | null
  drafts: { title: string; content: string; source_event_ids: number[]; confirm_hint: string }[]
  spans: SpanItem[]
  exec_id: number | null
  langsmith_run_id: string | null
  trace_url: string | null
  tracing_online: boolean
}

export interface ExecRecord {
  id: number
  agent_id: string
  agent_name: string
  model: string | null
  provider: string | null
  query: string | null
  cost_ms: number | null
  tool_calls: number
  steps: number
  result_status: string
  langsmith_run_id: string | null
  trace_url: string | null
  error_msg: string | null
  create_at: string
}

export interface ExecRecordDetail extends ExecRecord {
  session_id: number | null
  message_id: number | null
  trace_spans: SpanItem[]
  tracing_online: boolean
}

export interface RunStats {
  today_runs: number
  success_rate: number
  avg_cost_ms: number
  total_tool_calls: number
  fail_count: number
  need_input_count: number
}

export const modelApi = {
  list: (params?: { keyword?: string; provider?: string }) =>
    request<ModelItem[]>({ url: '/models', params }),

  create: (data: ModelForm) => request<ModelItem>({ url: '/models', method: 'post', data }),

  update: (id: number, data: ModelForm) =>
    request<ModelItem>({ url: `/models/${id}`, method: 'put', data }),

  remove: (id: number) => request<null>({ url: `/models/${id}`, method: 'delete' }),

  setDefault: (id: number) => request<ModelItem>({ url: `/models/${id}/default`, method: 'post' }),

  /** 探测要真的打一次上游接口，20s 内正常 */
  test: (id: number) => request<ModelTest>({ url: `/models/${id}/test`, method: 'post', timeout: 40000 }),
}

export const agentApi = {
  list: () => request<AgentItem[]>({ url: '/agents' }),

  get: (id: string) => request<AgentItem>({ url: `/agents/${id}` }),

  update: (
    id: string,
    data: {
      enabled?: number
      system_prompt?: string
      model?: string | null
      temperature?: number | null
      reset_prompt?: boolean
      reset_overrides?: boolean
    },
  ) => request<AgentItem>({ url: `/agents/${id}`, method: 'put', data }),

  /** 多轮工具调用 + 多次模型请求，30~60s 是常态 */
  run: (id: string, data: { question: string; model?: string; session_id?: number }) =>
    request<AgentRunResult>({
      url: `/agents/${id}/run`,
      method: 'post',
      data,
      timeout: 300000,
    }),

  execRecords: (params: {
    page?: number
    page_size?: number
    agent_id?: string
    result_status?: string
  }) => request<PageResult<ExecRecord>>({ url: '/agents/exec-records', params }),

  execDetail: (id: number) => request<ExecRecordDetail>({ url: `/agents/exec-records/${id}` }),

  stats: () => request<RunStats>({ url: '/agents/exec-records/stats' }),
}

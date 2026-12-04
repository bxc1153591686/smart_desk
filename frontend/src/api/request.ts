/**
 * 统一请求层：把后端的 {code,msg,data} 契约消化在这里，业务代码只拿 data。
 *
 * 无感刷新（设计要求的双 token）：
 * access 过期时后端返回 HTTP 401 + code=1002，这里挂起当前请求、只发一次 refresh，
 * 成功后把挂起的请求全部重放；刷新失败才清 token 并跳登录。
 * 并发场景必须"只发一次"——否则 5 个并发请求会同时刷新，refresh token 互相踩。
 */

import axios, { AxiosError, type AxiosRequestConfig, type InternalAxiosRequestConfig } from 'axios'
import { ElMessage } from 'element-plus'

import { clearTokens, getAccessToken, getRefreshToken, setTokens } from '@/utils/auth'
import { notifyTicketChanged } from '@/utils/ticketSync'
import type { ApiResponse, TokenPayload } from './types'

const BASE_URL = '/api/v1'

type RetriableConfig = InternalAxiosRequestConfig & { _retried?: boolean; silent?: boolean }

let unauthorizedHandler: (() => void) | null = null
let tokenRefreshedHandler: (() => void) | null = null
let refreshing: Promise<boolean> | null = null

/** 由 main.ts 注入跳登录动作，避免 request ↔ router ↺ store 循环依赖 */
export function setUnauthorizedHandler(fn: () => void): void {
  unauthorizedHandler = fn
}

/**
 * 刷新 token 成功后回调：后端会把最新权限码写进新 token，
 * 前端 profile 也必须跟着重取，否则菜单/按钮仍按旧权限显示。
 */
export function setTokenRefreshedHandler(fn: () => void): void {
  tokenRefreshedHandler = fn
}

function toLogin(): void {
  clearTokens()
  unauthorizedHandler?.()
}

/**
 * 写操作成功后广播给其它标签页。读接口（含 POST 的 AI 建议/导入预检）不广播，
 * 否则一线点一次「生成建议」就会把二线所有列表都无谓地刷一遍。
 */
const READ_ONLY_TICKET_POST = /\/tickets\/\d+\/(?:recommend|suggest-reply)$|\/tickets\/import\/check$/
function shouldBroadcastTicketChange(config?: InternalAxiosRequestConfig): boolean {
  if (!config) return false
  const method = (config.method ?? 'get').toLowerCase()
  if (!['post', 'put', 'patch', 'delete'].includes(method)) return false
  const url = config.url ?? ''
  if (!url.startsWith('/tickets') && !url.startsWith('/faq/')) return false
  return !READ_ONLY_TICKET_POST.test(url)
}

export const http = axios.create({ baseURL: BASE_URL, timeout: 15000 })

http.interceptors.request.use((config) => {
  const token = getAccessToken()
  if (token) config.headers.Authorization = `Bearer ${token}`
  return config
})

async function refreshToken(): Promise<boolean> {
  const refresh = getRefreshToken()
  if (!refresh) return false
  try {
    // 用裸 axios：走实例会再进拦截器，刷新失败时可能递归刷新
    const resp = await axios.post<ApiResponse<TokenPayload>>(`${BASE_URL}/auth/refresh`, {
      refresh_token: refresh,
    })
    const data = resp.data.data
    if (resp.data.code !== 0 || !data) return false
    setTokens(data.access_token, data.refresh_token)
    // 新 token 里是最新权限快照，通知 store 重取 profile；不重取的话
    // 改过的角色权限要等用户手动 F5 才生效。
    tokenRefreshedHandler?.()
    return true
  } catch {
    return false
  }
}

/** 没有响应体时（超时、断网、网关错误），axios 给的是英文，换成能照着处理的中文 */
function describeTransportError(error: AxiosError, fallback: string): string {
  const code = error.code
  if (code === 'ECONNABORTED' || error.message.includes('timeout')) {
    const ms = (error.config?.timeout as number | undefined) ?? 15000
    const seconds = Math.round(ms / 1000)
    return `请求超时（${seconds} 秒）：服务响应过慢，请稍后重试；AI 类操作可换更快的模型或把问题问小一点`
  }
  if (code === 'ERR_NETWORK') {
    return '连不上后端服务：请确认后端已启动（默认 127.0.0.1:8000），或检查代理设置'
  }
  const status = error.response?.status
  // 后端给了业务说明就以它为准，别用状态码把它盖掉
  if (fallback) return fallback
  if (status === 502 || status === 504) {
    return `网关无响应（HTTP ${status}）：后端可能正在重启或已退出，请稍后再试`
  }
  if (status && status >= 500) {
    return `服务端异常（HTTP ${status}）：请查看后端日志定位具体错误`
  }
  return '网络异常'
}

http.interceptors.response.use(
  (resp) => {
    const body = resp.data as ApiResponse<unknown>
    // 文件下载等非契约响应直接放行（本阶段没有，留口子比事后改拦截器便宜）
    if (body === null || typeof body !== 'object' || !('code' in body)) return resp.data
    if (body.code === 0) {
      if (shouldBroadcastTicketChange(resp.config)) notifyTicketChanged()
      return body.data
    }
    ElMessage.error(body.msg || '请求失败')
    return Promise.reject(new Error(body.msg))
  },
  async (error: AxiosError<ApiResponse<unknown>>) => {
    const { response, config } = error
    const cfg = config as RetriableConfig | undefined
    const body = response?.data
    const status = response?.status

    const shouldRefresh =
      status === 401 && (body?.code === 1002 || body?.code === 1001) && cfg && !cfg._retried

    if (shouldRefresh) {
      refreshing ??= refreshToken().finally(() => {
        refreshing = null
      })
      const ok = await refreshing
      if (ok && cfg) {
        cfg._retried = true
        // 重放：此时 request 拦截器会读到新 token
        return http.request(cfg)
      }
      toLogin()
      ElMessage.error('登录已过期，请重新登录')
      return Promise.reject(new Error('登录已过期'))
    }

    if (status === 401 || status === 403) {
      // 403 不跳登录：有权限但越权，提示即可，跳走反而让人不知道发生了什么
      if (status === 401) toLogin()
      ElMessage.error(body?.msg || (status === 403 ? '没有操作权限' : '登录已过期'))
      return Promise.reject(new Error(body?.msg || 'unauthorized'))
    }

    // silent 请求（周报轮询）自己处理失败：偶发一次超时不该弹红条打断等待，
    // 页面交给调用方按"连续失败才停"的容错逻辑处理。
    if (!cfg?.silent) ElMessage.error(describeTransportError(error, body?.msg || ''))
    return Promise.reject(error)
  },
)

/** 调用方可选 `silent`：请求失败时不弹全局红条，交给调用方自己处理（如周报轮询） */
export type RequestConfig = AxiosRequestConfig & { silent?: boolean }

/** 泛型包装：调用处 `request<T>({ url, method })` 直接拿到 T，不用二次断言 */
export function request<T>(config: RequestConfig): Promise<T> {
  // axios 的 request 第二泛型在不同版本间签名有变动（1.12 起多了 AxiosResponseResult），
  // 这里统一收敛一次断言，避免每个 api 文件都写 as
  return http.request(config) as unknown as Promise<T>
}

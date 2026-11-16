// token 持久化单独成模块：request.ts 要用它，store 也要用它，
// 放 store 里会形成 store ↔ request 的循环依赖。

import { ref } from 'vue'

export const ACCESS_KEY = 'smartdesk:access_token'
const REFRESH_KEY = 'smartdesk:refresh_token'

/**
 * access token 必须是响应式的。
 *
 * 2026-11-16 的 bug：`isLoggedIn = computed(() => Boolean(getAccessToken()))` 直接读
 * localStorage——它不是 Vue 的响应式源。首次计算发生在路由守卫拦未登录访问时，
 * 结果 false 被 computed 缓存；登录接口成功后 setTokens 只写 localStorage，不会让
 * computed 失效。于是登录页 router.replace(redirect) 时守卫仍读到 false，又被弹回
 * /login，表现为"点登录没反应，刷新一下才进得去"。
 *
 * 这里把 token 放进 ref，setTokens / clearTokens 同时更新 ref 和 localStorage，
 * computed 才有真正的响应式依赖。request.ts 刷新 token 也走 setTokens，登录态跟随。
 */
const accessToken = ref<string | null>(
  typeof window === 'undefined' ? null : localStorage.getItem(ACCESS_KEY),
)

if (typeof window !== 'undefined') {
  // 另一个标签页登录/退出时同步本标签的登录态，免得两个标签看到不同的菜单
  window.addEventListener('storage', (event) => {
    if (event.key === ACCESS_KEY) accessToken.value = event.newValue
  })
}

export function getAccessToken(): string | null {
  return accessToken.value
}

export function getRefreshToken(): string | null {
  return localStorage.getItem(REFRESH_KEY)
}

export function setTokens(access: string, refresh: string): void {
  localStorage.setItem(ACCESS_KEY, access)
  localStorage.setItem(REFRESH_KEY, refresh)
  accessToken.value = access
}

export function clearTokens(): void {
  localStorage.removeItem(ACCESS_KEY)
  localStorage.removeItem(REFRESH_KEY)
  accessToken.value = null
}

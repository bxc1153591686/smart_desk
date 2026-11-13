// token 持久化单独成模块：request.ts 要用它，store 也要用它，
// 放 store 里会形成 store ↔ request 的循环依赖。

const ACCESS_KEY = 'smartdesk:access_token'
const REFRESH_KEY = 'smartdesk:refresh_token'

export function getAccessToken(): string | null {
  return localStorage.getItem(ACCESS_KEY)
}

export function getRefreshToken(): string | null {
  return localStorage.getItem(REFRESH_KEY)
}

export function setTokens(access: string, refresh: string): void {
  localStorage.setItem(ACCESS_KEY, access)
  localStorage.setItem(REFRESH_KEY, refresh)
}

export function clearTokens(): void {
  localStorage.removeItem(ACCESS_KEY)
  localStorage.removeItem(REFRESH_KEY)
}

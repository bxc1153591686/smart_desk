// token 持久化单独成模块：request.ts 要用它，store 也要用它，
// 放 store 里会形成 store ↔ request 的循环依赖。

import { ref } from 'vue'

export const ACCESS_KEY = 'smartdesk:access_token'
const REFRESH_KEY = 'smartdesk:refresh_token'

/**
 * 登录位（session profile）：同一浏览器里同时登录多个账号用。
 *
 * 问题的来源：token 存在 localStorage，而 localStorage 是「按 origin」隔离的。
 * 127.0.0.1:5173 下开三个标签页，第一个标签登录 admin、第二个标签登录 reporter 时，
 * 第二个标签的写入会把第一个标签的 token 覆盖掉——storage 事件还会把它同步过去，
 * 于是所有标签页都变成同一个账号。这不是 bug，是 localStorage 的语义。
 *
 * 做法：登录位名字记在 sessionStorage 里，sessionStorage 天然是「每个标签页一份」；
 * token 的 key 再按登录位加后缀，不同登录位各存一份 token，互不覆盖、互不同步。
 * 默认（没指定登录位）key 与原来完全一致，单账号使用行为不变。
 */
const PROFILE_KEY = 'smartdesk:session_profile'
const PROFILE_PATTERN = /^[a-z0-9]{1,8}$/

function sanitizeProfile(raw: string | null): string {
  const name = (raw ?? '').trim().toLowerCase()
  return PROFILE_PATTERN.test(name) ? name : ''
}

/**
 * 从地址栏 `?profile=b` 取登录位，写进 sessionStorage 后把参数从地址里抹掉，
 * 免得刷新一次又被重放一遍、也免得分享链接时带个奇怪的参数。
 *
 * 必须在读取任何 token 之前执行，所以直接放在模块顶层（本模块是登录态的最上游）。
 */
function initProfile(): string {
  if (typeof window === 'undefined') return ''
  let current = sanitizeProfile(sessionStorage.getItem(PROFILE_KEY))
  try {
    const url = new URL(window.location.href)
    const fromUrl = sanitizeProfile(url.searchParams.get('profile'))
    if (fromUrl) {
      current = fromUrl
      sessionStorage.setItem(PROFILE_KEY, fromUrl)
      url.searchParams.delete('profile')
      window.history.replaceState(window.history.state, '', url.toString())
    }
  } catch {
    // 地址解析失败就沿用 sessionStorage 里的值，不影响登录
  }
  return current
}

const profile = initProfile()

/** 本标签页的登录位；空字符串表示默认登录位（单账号使用时的原行为） */
export function getSessionProfile(): string {
  return profile
}

function storageKey(base: string): string {
  return profile ? `${base}#${profile}` : base
}

/** 本登录位对应的 access token key：storage 事件要靠它区分「谁写的」 */
export function accessTokenKey(): string {
  return storageKey(ACCESS_KEY)
}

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
  typeof window === 'undefined' ? null : localStorage.getItem(accessTokenKey()),
)

if (typeof window !== 'undefined') {
  // 同一个登录位的其他标签页登录/退出时同步；不同登录位刻意不同步
  window.addEventListener('storage', (event) => {
    if (event.key === accessTokenKey()) accessToken.value = event.newValue
  })
}

export function getAccessToken(): string | null {
  return accessToken.value
}

export function getRefreshToken(): string | null {
  return localStorage.getItem(storageKey(REFRESH_KEY))
}

export function setTokens(access: string, refresh: string): void {
  localStorage.setItem(storageKey(ACCESS_KEY), access)
  localStorage.setItem(storageKey(REFRESH_KEY), refresh)
  accessToken.value = access
}

export function clearTokens(): void {
  localStorage.removeItem(storageKey(ACCESS_KEY))
  localStorage.removeItem(storageKey(REFRESH_KEY))
  accessToken.value = null
}

const PROFILE_ALLOC_PREFIX = 'smartdesk:profile_alloc:'

/**
 * 演示用：多开登录位。
 *
 * 旧版只从 b~f 里挑空位，且只按"当前还有没有 token"判断占用。反复点几次后
 * b~f 的 token key 都在，兜底分支会一直返回 f——新标签又拿到 f 的 token，
 * 表现为"新开独立登录位"打开的是同一个账号；随后在任一标签退出/登录，
 * storage 事件再把两个标签同步成同一个账号。
 *
 * 现在改成 p1、p2… 递增分配，并给每个登录位留一个永久分配标记：
 * - 即使旧标签已退出、token 被清掉，也不会被重复分配；
 * - 新标签带 `?profile=pN` 覆盖 sessionStorage，配合 noopener 真正独立。
 */
export function nextFreeProfile(): string {
  if (typeof window === 'undefined') return 'p1'
  const used = new Set<string>([profile])
  for (let i = 0; i < localStorage.length; i += 1) {
    const key = localStorage.key(i)
    if (!key) continue
    if (key.startsWith(`${ACCESS_KEY}#`)) used.add(key.slice(ACCESS_KEY.length + 1))
    if (key.startsWith(PROFILE_ALLOC_PREFIX)) used.add(key.slice(PROFILE_ALLOC_PREFIX.length))
  }
  let seq = 1
  let name = `p${seq.toString(36)}`
  while (used.has(name)) {
    seq += 1
    name = `p${seq.toString(36)}`
  }
  // 先占住名字再返回，避免两个标签几乎同时点击时拿到同一个登录位
  localStorage.setItem(PROFILE_ALLOC_PREFIX + name, '1')
  return name
}

/** 新开一个标签页并给它一个空闲登录位，用来同时登录另一个账号做演示 */
export function openIndependentLogin(): void {
  if (typeof window === 'undefined') return
  const url = new URL('/', window.location.href)
  url.searchParams.set('profile', nextFreeProfile())
  window.open(url.toString(), '_blank', 'noopener')
}

import { isRef, watch, type Ref } from 'vue'

import { useUserStore } from '@/stores/user'

/**
 * 视图状态持久化：F5 / 切到别的菜单再回来，停在上次看的筛选、标签、草稿。
 *
 * 为什么不用 keep-alive：工单流程里「切回来要看到最新数据」很重要
 * （例如分派后切到专家台要立刻看到新单），keep-alive 缓存整个组件会让数据不刷新。
 * 这里只持久化「视图意图」，每次挂载仍重新取数，兼顾状态连续与数据新鲜。
 * key 带用户 id，避免管理员 / 报单人 / 一线 / 二线之间串状态。
 */
const NS = 'smartdesk:view'

// 页面 setup 时固定当前账号：避免退出登录后再写 watch 把状态串到 anon key 下。
// 账号切换会整页重新加载，模块重新初始化，缓存会自然刷新。
let cachedUser: string | null = null
function currentUser(): string {
  if (cachedUser !== null) return cachedUser
  try {
    cachedUser = String(useUserStore().profile?.id ?? 'anon')
  } catch {
    cachedUser = 'anon'
  }
  return cachedUser
}

function storageKey(name: string): string {
  return `${NS}:${name}:${currentUser()}`
}

function readRaw(name: string): unknown {
  if (typeof window === 'undefined') return null
  try {
    const raw = window.localStorage.getItem(storageKey(name))
    return raw ? JSON.parse(raw) : null
  } catch {
    return null
  }
}

function writeRaw(name: string, value: unknown): void {
  if (typeof window === 'undefined') return
  try {
    window.localStorage.setItem(storageKey(name), JSON.stringify(value))
  } catch {
    // 隐私模式 / 配额满时静默降级，不影响功能
  }
}

/** 恢复对象型状态，作为 reactive(...) 的初始值。只认默认值里已有的键，防旧数据串入。 */
export function restoreView<T extends Record<string, unknown>>(name: string, defaults: T): T {
  const out: Record<string, unknown> = { ...defaults }
  const saved = readRaw(name)
  if (saved && typeof saved === 'object' && !Array.isArray(saved)) {
    for (const k of Object.keys(defaults)) {
      const v = (saved as Record<string, unknown>)[k]
      if (v !== undefined) out[k] = v
    }
  }
  return out as T
}

/** 恢复单值状态，作为 ref(...) 的初始值。 */
export function restoreValue<T>(name: string, fallback: T): T {
  const saved = readRaw(name)
  if (saved && typeof saved === 'object' && 'value' in saved) {
    return (saved as { value: T }).value
  }
  return fallback
}

/** 订阅状态变化并写回 localStorage。对象 deep 监听，ref 自动解包。 */
export function watchPersisted<T>(name: string, source: T | Ref<T>): void {
  if (isRef(source)) {
    watch(source, (v) => writeRaw(name, { value: v }))
  } else {
    watch(source as object, (v) => writeRaw(name, v), { deep: true })
  }
}

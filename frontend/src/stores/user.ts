/**
 * 当前用户 store：token 存 localStorage，权限码来自后端 token 快照。
 *
 * 权限判断只在前端做"显示/隐藏"，真正的拦截在后端 require_permission——
 * 前端 hasPerm 让人看不到点不动的按钮，不是安全边界。
 */

import { computed, ref } from 'vue'
import { defineStore } from 'pinia'

import { authApi, type LoginParams } from '@/api/auth'
import type { UserProfile } from '@/api/types'
import { accessTokenKey, clearTokens, getAccessToken, setTokens } from '@/utils/auth'

export const useUserStore = defineStore('user', () => {
  const profile = ref<UserProfile | null>(null)

  const permSet = computed(() => new Set(profile.value?.perms ?? []))
  const isAdmin = computed(() => profile.value?.role_code === 'admin')
  const isLoggedIn = computed(() => Boolean(getAccessToken()))

  async function login(params: LoginParams): Promise<void> {
    const data = await authApi.login(params)
    setTokens(data.access_token, data.refresh_token)
    profile.value = data.user
  }

  /** 刷新页面后恢复：token 还在但内存里没有 profile */
  async function fetchProfile(): Promise<void> {
    profile.value = await authApi.me()
  }

  function logout(): void {
    clearTokens()
    profile.value = null
  }

  // 另一个标签页登录/退出时，auth.ts 只同步了 token；profile 留在内存里会
  // 出现"显示的是 A 的姓名和菜单、请求用的却是 B 的 token"。这里跟着重取。
  // 只认本登录位的 key：多开演示时另一个登录位的账号切换不该影响这个标签页。
  if (typeof window !== 'undefined') {
    window.addEventListener('storage', (event) => {
      if (event.key !== accessTokenKey()) return
      profile.value = null
      if (getAccessToken()) void fetchProfile()
    })
  }

  function hasPerm(code: string | string[]): boolean {
    if (isAdmin.value) return true
    if (Array.isArray(code)) return code.some((c) => permSet.value.has(c))
    return permSet.value.has(code)
  }

  return { profile, isAdmin, isLoggedIn, login, fetchProfile, logout, hasPerm }
})

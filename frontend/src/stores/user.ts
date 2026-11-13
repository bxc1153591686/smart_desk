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
import { clearTokens, getAccessToken, setTokens } from '@/utils/auth'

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

  function hasPerm(code: string | string[]): boolean {
    if (isAdmin.value) return true
    if (Array.isArray(code)) return code.some((c) => permSet.value.has(c))
    return permSet.value.has(code)
  }

  return { profile, isAdmin, isLoggedIn, login, fetchProfile, logout, hasPerm }
})

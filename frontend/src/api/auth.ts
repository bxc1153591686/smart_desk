import { request } from './request'
import type { TokenPayload, UserProfile } from './types'

export interface LoginParams {
  username: string
  password: string
}

export interface RegisterParams {
  username: string
  password: string
  name: string
  employee_no?: string
  campus?: string
}

export const authApi = {
  login: (data: LoginParams) => request<TokenPayload>({ url: '/auth/login', method: 'post', data }),

  register: (data: RegisterParams) =>
    request<TokenPayload>({ url: '/auth/register', method: 'post', data }),

  me: () => request<UserProfile>({ url: '/auth/me' }),

  changePassword: (data: { old_password: string; new_password: string }) =>
    request<null>({ url: '/auth/change-password', method: 'post', data }),
}

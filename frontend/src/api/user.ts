import { request } from './request'
import type { PageResult, UserItem } from './types'

export interface UserQuery {
  page?: number
  page_size?: number
  keyword?: string
  role_id?: number
  status?: number
}

export interface UserPayload {
  username?: string
  password?: string
  name?: string
  employee_no?: string | null
  role_id?: number
  campus?: string | null
  status?: number
}

export const userApi = {
  list: (params: UserQuery) => request<PageResult<UserItem>>({ url: '/users', params }),

  get: (id: number) => request<UserItem>({ url: `/users/${id}` }),

  create: (data: UserPayload) => request<UserItem>({ url: '/users', method: 'post', data }),

  update: (id: number, data: UserPayload) =>
    request<UserItem>({ url: `/users/${id}`, method: 'put', data }),

  remove: (id: number) => request<null>({ url: `/users/${id}`, method: 'delete' }),

  resetPassword: (id: number, newPassword: string) =>
    request<null>({ url: `/users/${id}/reset-password`, method: 'post', data: { new_password: newPassword } }),
}

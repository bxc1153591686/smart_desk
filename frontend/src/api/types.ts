// 与后端 schemas 逐字对齐的类型。改了后端出参必须同步这里，
// 前端不做 any 兜底——字段名错了应该在 vue-tsc 阶段就报出来。

export interface ApiResponse<T> {
  code: number
  msg: string
  data: T | null
}

export interface PageResult<T> {
  items: T[]
  total: number
  page: number
  page_size: number
}

export interface UserProfile {
  id: number
  username: string
  name: string
  role_code: string
  role_name: string
  campus: string | null
  expert_group: string | null
  expert_group_name: string | null
  perms: string[]
}

export interface TokenPayload {
  access_token: string
  refresh_token: string
  token_type: string
  expires_in: number
  user: UserProfile
}

export interface UserItem {
  id: number
  username: string
  name: string
  employee_no: string | null
  role_id: number
  role_code: string
  role_name: string
  campus: string | null
  expert_group: string | null
  status: number
  last_login_at: string | null
  create_at: string
}

export interface PermissionItem {
  id: number
  code: string
  module: string
  action: string
  name: string
}

export interface RoleItem {
  id: number
  code: string
  name: string
  is_builtin: number
  remark: string | null
  user_count: number
  permission_codes: string[]
}

export interface RolePermission {
  role_id: number
  permission_ids: number[]
  permission_codes: string[]
}

export interface DictItem {
  id: number
  dict_type: string
  dict_key: string
  dict_value: string
  sort: number
  remark: string | null
}

export interface OpLogItem {
  id: number
  username: string | null
  module: string
  action: string
  target: string | null
  detail: Record<string, unknown> | null
  ip: string | null
  create_at: string
}

/** 日志模块下拉项：module 为库里实际出现的值，total 为该模块条数 */
export interface OpLogModule {
  module: string
  total: number
}

import { request } from './request'
import type {
  DictItem,
  OpLogItem,
  OpLogModule,
  PageResult,
  PermissionItem,
  RoleItem,
  RolePermission,
} from './types'

export const systemApi = {
  listRoles: () => request<RoleItem[]>({ url: '/system/roles' }),

  listPermissions: () => request<PermissionItem[]>({ url: '/system/permissions' }),

  getRolePermissions: (roleId: number) =>
    request<RolePermission>({ url: `/system/roles/${roleId}/permissions` }),

  saveRolePermissions: (roleId: number, permissionIds: number[]) =>
    request<RolePermission>({
      url: `/system/roles/${roleId}/permissions`,
      method: 'put',
      data: { permission_ids: permissionIds },
    }),

  listDicts: (dictType?: string) =>
    request<DictItem[]>({ url: '/system/dicts', params: { dict_type: dictType } }),

  createDict: (data: Omit<DictItem, 'id'>) =>
    request<DictItem>({ url: '/system/dicts', method: 'post', data }),

  updateDict: (id: number, data: Partial<Pick<DictItem, 'dict_value' | 'sort' | 'remark'>>) =>
    request<DictItem>({ url: `/system/dicts/${id}`, method: 'put', data }),

  removeDict: (id: number) => request<null>({ url: `/system/dicts/${id}`, method: 'delete' }),

  listLogs: (params: { page?: number; page_size?: number; module?: string; username?: string }) =>
    request<PageResult<OpLogItem>>({ url: '/system/logs', params }),

  listLogModules: () => request<OpLogModule[]>({ url: '/system/logs/modules' }),
}

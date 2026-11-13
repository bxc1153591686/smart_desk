<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'

import { systemApi } from '@/api/system'
import type { PermissionItem, RoleItem } from '@/api/types'

const MODULE_LABEL: Record<string, string> = {
  ticket: '工单',
  faq: 'FAQ',
  kb: '知识库',
  eval: '问答评估',
  agent: '智能体',
  model: '模型服务',
  system: '系统管理',
}

const roles = ref<RoleItem[]>([])
const permissions = ref<PermissionItem[]>([])
const selectedId = ref<number | null>(null)
const checked = ref<number[]>([])
const saving = ref(false)
const loading = ref(false)

const selectedRole = computed(() => roles.value.find((r) => r.id === selectedId.value) ?? null)
const isAdminRole = computed(() => selectedRole.value?.code === 'admin')

// 按模块分组：矩阵按"模块.动作"勾选，前端也按模块成行展示
const grouped = computed(() => {
  const map = new Map<string, PermissionItem[]>()
  for (const p of permissions.value) {
    const list = map.get(p.module) ?? []
    list.push(p)
    map.set(p.module, list)
  }
  return [...map.entries()].map(([module, items]) => ({
    module,
    label: MODULE_LABEL[module] ?? module,
    items,
  }))
})

async function loadBase(): Promise<void> {
  loading.value = true
  try {
    const [roleList, permList] = await Promise.all([
      systemApi.listRoles(),
      systemApi.listPermissions(),
    ])
    roles.value = roleList
    permissions.value = permList
    if (roleList.length && selectedId.value === null) {
      selectedId.value = roleList[0].id
      await loadRolePerms()
    }
  } finally {
    loading.value = false
  }
}

async function loadRolePerms(): Promise<void> {
  if (selectedId.value === null) return
  loading.value = true
  try {
    const data = await systemApi.getRolePermissions(selectedId.value)
    checked.value = data.permission_ids
  } finally {
    loading.value = false
  }
}

async function selectRole(role: RoleItem): Promise<void> {
  selectedId.value = role.id
  await loadRolePerms()
}

function toggleModule(items: PermissionItem[], value: boolean | string | number): void {
  const ids = items.map((i) => i.id)
  checked.value = value
    ? [...new Set([...checked.value, ...ids])]
    : checked.value.filter((id) => !ids.includes(id))
}

function moduleChecked(items: PermissionItem[]): boolean {
  return items.every((i) => checked.value.includes(i.id))
}

async function save(): Promise<void> {
  if (selectedId.value === null) return
  await ElMessageBox.confirm(
    '权限矩阵保存后，该角色的用户需要重新登录才会生效（access token 里存的是登录时的权限快照）。',
    '保存权限矩阵',
    { confirmButtonText: '保存', cancelButtonText: '取消', type: 'info' },
  )
  saving.value = true
  try {
    await systemApi.saveRolePermissions(selectedId.value, checked.value)
    ElMessage.success('已保存，请通知该角色用户重新登录')
    await loadBase()
  } finally {
    saving.value = false
  }
}

onMounted(loadBase)
</script>

<template>
  <div class="sd-page">
    <el-row :gutter="16" class="row">
      <el-col :span="6">
        <el-card shadow="never" class="sd-card" v-loading="loading">
          <template #header>内置角色</template>
          <div
            v-for="role in roles"
            :key="role.id"
            class="role-item"
            :class="{ active: role.id === selectedId }"
            @click="selectRole(role)"
          >
            <div class="role-name">
              {{ role.name }}
              <el-tag v-if="role.is_builtin" size="small" effect="plain" type="info">内置</el-tag>
            </div>
            <div class="role-meta">
              {{ role.code }} · {{ role.user_count }} 人 · {{ role.permission_codes.length }} 项权限
            </div>
          </div>
        </el-card>
      </el-col>

      <el-col :span="18">
        <el-card shadow="never" class="sd-card" v-loading="loading">
          <template #header>
            <div class="matrix-header">
              <div>
                <span class="matrix-title">{{ selectedRole?.name ?? '—' }} 的权限矩阵</span>
                <span class="matrix-sub">按「模块.动作」勾选，Agent 工具契约复用同一套权限码</span>
              </div>
              <el-button
                type="primary"
                :disabled="isAdminRole || selectedId === null"
                :loading="saving"
                @click="save"
              >
                保存矩阵
              </el-button>
            </div>
          </template>

          <el-alert
            v-if="isAdminRole"
            type="warning"
            :closable="false"
            show-icon
            title="管理员角色固定拥有全部权限，不可修改（防止把自己锁在系统管理页之外）"
            class="tip"
          />

          <div v-for="group in grouped" :key="group.module" class="module-row">
            <div class="module-head">
              <el-checkbox
                :model-value="moduleChecked(group.items)"
                :disabled="isAdminRole"
                :indeterminate="!moduleChecked(group.items) && group.items.some((i) => checked.includes(i.id))"
                @change="(v: boolean | string | number) => toggleModule(group.items, v)"
              >
                {{ group.label }}
              </el-checkbox>
            </div>
            <div class="module-body">
              <el-checkbox
                v-for="item in group.items"
                :key="item.id"
                :model-value="checked.includes(item.id)"
                :disabled="isAdminRole"
                @change="
                  (v: boolean | string | number) => {
                    if (v) checked = [...checked, item.id]
                    else checked = checked.filter((id) => id !== item.id)
                  }
                "
              >
                {{ item.name }}
                <span class="code">{{ item.code }}</span>
              </el-checkbox>
            </div>
          </div>
        </el-card>
      </el-col>
    </el-row>
  </div>
</template>

<style scoped>
.row {
  height: 100%;
}

.role-item {
  padding: 10px 12px;
  border-radius: var(--sd-radius);
  cursor: pointer;
  border: 1px solid transparent;
  margin-bottom: 6px;
}

.role-item:hover {
  background: var(--sd-primary-weak);
}

.role-item.active {
  background: var(--sd-primary-weak);
  border-color: var(--sd-primary);
}

.role-name {
  display: flex;
  align-items: center;
  gap: 6px;
  font-weight: 600;
  margin-bottom: 4px;
}

.role-meta {
  font-size: 12px;
  color: var(--sd-text-sub);
}

.matrix-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
}

.matrix-title {
  font-weight: 600;
  margin-right: 10px;
}

.matrix-sub {
  color: var(--sd-text-sub);
  font-size: 12px;
}

.tip {
  margin-bottom: 12px;
}

.module-row {
  display: grid;
  grid-template-columns: 140px 1fr;
  gap: 12px;
  padding: 10px 0;
  border-bottom: 1px dashed var(--sd-border);
}

.module-head {
  font-weight: 600;
}

.module-body {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 18px;
}

.code {
  color: var(--sd-text-sub);
  font-size: 11px;
  margin-left: 4px;
}
</style>

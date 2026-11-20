<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox, type FormInstance, type FormRules } from 'element-plus'

import { systemApi } from '@/api/system'
import type { RoleItem, UserItem } from '@/api/types'
import { userApi } from '@/api/user'
import { usePagination } from '@/composables/usePagination'
import { restoreView, watchPersisted } from '@/composables/usePersistedView'
import { formatTime } from '@/utils/format'

const roles = ref<RoleItem[]>([])

const filters = reactive(
  restoreView('user-filters', {
    keyword: '',
    role_id: undefined as number | undefined,
    status: undefined as number | undefined,
  }),
)
watchPersisted('user-filters', filters)

const { page, pageSize, total, rows, loading, load, reset } = usePagination<UserItem>(
  (p, size) =>
    userApi.list({
      page: p,
      page_size: size,
      keyword: filters.keyword || undefined,
      role_id: filters.role_id,
      status: filters.status,
    }),
)

async function loadRoles(): Promise<void> {
  roles.value = await systemApi.listRoles()
}

onMounted(async () => {
  await loadRoles()
  await load()
})

// ---------- 新增 / 编辑 ----------
const dialogVisible = ref(false)
const editingId = ref<number | null>(null)
const submitting = ref(false)
const formRef = ref<FormInstance>()

const form = reactive({
  username: '',
  password: '',
  name: '',
  employee_no: '',
  role_id: undefined as number | undefined,
  campus: '',
  status: 1,
})

const rules: FormRules = {
  username: [
    { required: true, message: '请输入登录名', trigger: 'blur' },
    { pattern: /^[a-zA-Z0-9_.-]{2,50}$/, message: '2-50 位字母/数字/下划线/点/横线', trigger: 'blur' },
  ],
  password: [{ min: 8, max: 72, message: '密码至少 8 位', trigger: 'blur' }],
  name: [{ required: true, message: '请输入姓名', trigger: 'blur' }],
  role_id: [{ required: true, message: '请选择角色', trigger: 'change' }],
}

function openCreate(): void {
  editingId.value = null
  Object.assign(form, {
    username: '',
    password: '',
    name: '',
    employee_no: '',
    role_id: undefined,
    campus: '',
    status: 1,
  })
  dialogVisible.value = true
}

function openEdit(row: UserItem): void {
  editingId.value = row.id
  Object.assign(form, {
    username: row.username,
    password: '',
    name: row.name,
    employee_no: row.employee_no ?? '',
    role_id: row.role_id,
    campus: row.campus ?? '',
    status: row.status,
  })
  dialogVisible.value = true
}

async function submit(): Promise<void> {
  const valid = await formRef.value?.validate().catch(() => false)
  if (!valid) return

  submitting.value = true
  try {
    if (editingId.value === null) {
      await userApi.create({
        username: form.username,
        password: form.password,
        name: form.name,
        employee_no: form.employee_no || null,
        role_id: form.role_id,
        campus: form.campus || null,
        status: form.status,
      })
      ElMessage.success('用户已创建')
    } else {
      // 登录名与密码不在这里改：改名会影响工单归属的可读性，密码走单独的「重置密码」
      await userApi.update(editingId.value, {
        name: form.name,
        employee_no: form.employee_no || null,
        role_id: form.role_id,
        campus: form.campus || null,
        status: form.status,
      })
      ElMessage.success('用户已更新')
    }
    dialogVisible.value = false
    await load()
  } finally {
    submitting.value = false
  }
}

// ---------- 启停 ----------
async function toggleStatus(row: UserItem): Promise<void> {
  const next = row.status === 1 ? 0 : 1
  try {
    await userApi.update(row.id, { status: next })
    row.status = next
    ElMessage.success(next === 1 ? '已启用' : '已停用')
  } catch {
    // 拦截器已提示（例如"不能停用自己的账号"），这里靠失败后重新拉取纠正开关状态
    await load()
  }
}

// ---------- 重置密码 ----------
async function resetPassword(row: UserItem): Promise<void> {
  const { value } = await ElMessageBox.prompt(
    `为 ${row.username} 设置新密码（至少 8 位，用户下次登录生效）`,
    '重置密码',
    {
      inputType: 'password',
      inputPattern: /^.{8,72}$/,
      inputErrorMessage: '密码长度需在 8-72 位之间',
      confirmButtonText: '确认重置',
      cancelButtonText: '取消',
    },
  )
  await userApi.resetPassword(row.id, value)
  ElMessage.success('密码已重置')
}

// ---------- 删除 ----------
async function remove(row: UserItem): Promise<void> {
  await ElMessageBox.confirm(
    `确认删除用户 ${row.username}？历史工单的提单人/处理人仍会保留该账号标识（软删除）。`,
    '删除用户',
    { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' },
  )
  await userApi.remove(row.id)
  ElMessage.success('已删除')
  await load()
}
</script>

<template>
  <div class="sd-page">
    <el-card shadow="never" class="sd-card">
      <div class="sd-toolbar">
        <el-input
          v-model="filters.keyword"
          placeholder="登录名 / 姓名 / 工号"
          clearable
          style="width: 220px"
          @keyup.enter="reset"
        />
        <el-select v-model="filters.role_id" placeholder="全部角色" clearable style="width: 150px">
          <el-option v-for="r in roles" :key="r.id" :label="r.name" :value="r.id" />
        </el-select>
        <el-select v-model="filters.status" placeholder="全部状态" clearable style="width: 130px">
          <el-option label="启用" :value="1" />
          <el-option label="停用" :value="0" />
        </el-select>
        <el-button type="primary" @click="reset">查询</el-button>
        <el-button
          @click="
            () => {
              filters.keyword = ''
              filters.role_id = undefined
              filters.status = undefined
              reset()
            }
          "
        >
          重置
        </el-button>
        <div class="spacer" />
        <el-button type="primary" plain @click="openCreate">
          <el-icon><Plus /></el-icon>新增用户
        </el-button>
      </div>

      <el-alert
        type="info"
        :closable="false"
        show-icon
        title="姓名与工号按红线要求脱敏展示（保留首尾字符），库中仍存原值用于溯源。"
        class="tip"
      />

      <el-table v-loading="loading" :data="rows" border stripe>
        <el-table-column prop="username" label="登录名" min-width="120" />
        <el-table-column prop="name" label="姓名（脱敏）" min-width="110" />
        <el-table-column prop="employee_no" label="工号（脱敏）" min-width="110" />
        <el-table-column label="角色" min-width="110">
          <template #default="{ row }">
            <el-tag size="small" effect="plain">{{ row.role_name }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="campus" label="园区" min-width="90" />
        <el-table-column label="状态" width="90">
          <template #default="{ row }">
            <el-switch :model-value="row.status" :active-value="1" :inactive-value="0" @click.prevent="toggleStatus(row)" />
          </template>
        </el-table-column>
        <el-table-column label="最后登录" min-width="140">
          <template #default="{ row }">{{ formatTime(row.last_login_at) }}</template>
        </el-table-column>
        <el-table-column label="创建时间" min-width="140">
          <template #default="{ row }">{{ formatTime(row.create_at) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="210" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="openEdit(row)">编辑</el-button>
            <el-button link type="primary" @click="resetPassword(row)">重置密码</el-button>
            <el-button link type="danger" @click="remove(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>

      <div class="sd-pager">
        <el-pagination
          v-model:current-page="page"
          v-model:page-size="pageSize"
          :total="total"
          :page-sizes="[10, 20, 50, 100]"
          layout="total, sizes, prev, pager, next, jumper"
          @current-change="load"
          @size-change="reset"
        />
      </div>
    </el-card>

    <el-dialog
      v-model="dialogVisible"
      :title="editingId === null ? '新增用户' : '编辑用户'"
      width="520px"
      destroy-on-close
    >
      <el-form ref="formRef" :model="form" :rules="rules" label-width="88px">
        <el-form-item label="登录名" prop="username">
          <el-input v-model="form.username" :disabled="editingId !== null" placeholder="字母/数字/下划线" />
        </el-form-item>
        <el-form-item v-if="editingId === null" label="初始密码" prop="password">
          <el-input v-model="form.password" type="password" show-password placeholder="至少 8 位" />
        </el-form-item>
        <el-form-item label="姓名" prop="name">
          <el-input v-model="form.name" placeholder="真实姓名（出参会脱敏）" />
        </el-form-item>
        <el-form-item label="工号">
          <el-input v-model="form.employee_no" placeholder="选填，如 E10023" />
        </el-form-item>
        <el-form-item label="角色" prop="role_id">
          <el-select v-model="form.role_id" placeholder="请选择" style="width: 100%">
            <el-option v-for="r in roles" :key="r.id" :label="`${r.name}（${r.code}）`" :value="r.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="园区">
          <el-select v-model="form.campus" placeholder="选填" clearable style="width: 100%">
            <el-option label="总部园区" value="HQ" />
            <el-option label="东区园区" value="EAST" />
            <el-option label="西区园区" value="WEST" />
          </el-select>
        </el-form-item>
        <el-form-item label="状态">
          <el-radio-group v-model="form.status">
            <el-radio :value="1">启用</el-radio>
            <el-radio :value="0">停用</el-radio>
          </el-radio-group>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submit">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.spacer {
  flex: 1;
}

.tip {
  margin-bottom: 12px;
}
</style>

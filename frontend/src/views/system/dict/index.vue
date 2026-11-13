<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox, type FormInstance, type FormRules } from 'element-plus'

import { systemApi } from '@/api/system'
import type { DictItem } from '@/api/types'

const TYPE_LABEL: Record<string, string> = {
  ticket_group: '专业组',
  ticket_status: '工单状态',
  ticket_type: '工单类型',
  campus: '园区',
  faq_status: 'FAQ 状态',
  batch_status: '批次状态',
}

const rows = ref<DictItem[]>([])
const loading = ref(false)
const dictType = ref<string>('')

const typeOptions = computed(() => {
  const set = new Set(rows.value.map((r) => r.dict_type))
  return [...set].map((t) => ({ value: t, label: `${TYPE_LABEL[t] ?? t}（${t}）` }))
})

async function load(): Promise<void> {
  loading.value = true
  try {
    rows.value = await systemApi.listDicts(dictType.value || undefined)
  } finally {
    loading.value = false
  }
}

onMounted(load)

// ---------- 新增 / 编辑 ----------
const dialogVisible = ref(false)
const editingId = ref<number | null>(null)
const submitting = ref(false)
const formRef = ref<FormInstance>()

const form = reactive({ dict_type: '', dict_key: '', dict_value: '', sort: 0, remark: '' })

const rules: FormRules = {
  dict_type: [{ required: true, message: '请输入字典类型', trigger: 'blur' }],
  dict_key: [{ required: true, message: '请输入字典键', trigger: 'blur' }],
  dict_value: [{ required: true, message: '请输入展示值', trigger: 'blur' }],
}

function openCreate(): void {
  editingId.value = null
  Object.assign(form, {
    dict_type: dictType.value || 'ticket_group',
    dict_key: '',
    dict_value: '',
    sort: 0,
    remark: '',
  })
  dialogVisible.value = true
}

function openEdit(row: DictItem): void {
  editingId.value = row.id
  Object.assign(form, {
    dict_type: row.dict_type,
    dict_key: row.dict_key,
    dict_value: row.dict_value,
    sort: row.sort,
    remark: row.remark ?? '',
  })
  dialogVisible.value = true
}

async function submit(): Promise<void> {
  const valid = await formRef.value?.validate().catch(() => false)
  if (!valid) return
  submitting.value = true
  try {
    if (editingId.value === null) {
      await systemApi.createDict({
        dict_type: form.dict_type,
        dict_key: form.dict_key,
        dict_value: form.dict_value,
        sort: form.sort,
        remark: form.remark || null,
      })
      ElMessage.success('字典项已新增')
    } else {
      // 类型与键是业务标识，已写入工单历史数据，不允许改
      await systemApi.updateDict(editingId.value, {
        dict_value: form.dict_value,
        sort: form.sort,
        remark: form.remark || null,
      })
      ElMessage.success('字典项已更新')
    }
    dialogVisible.value = false
    await load()
  } finally {
    submitting.value = false
  }
}

async function remove(row: DictItem): Promise<void> {
  await ElMessageBox.confirm(
    `删除后前端下拉将不再出现「${row.dict_value}」，历史数据里的 ${row.dict_key} 仍可解析（软删除）。`,
    '删除字典项',
    { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' },
  )
  await systemApi.removeDict(row.id)
  ElMessage.success('已删除')
  await load()
}
</script>

<template>
  <div class="sd-page">
    <el-card shadow="never" class="sd-card">
      <div class="sd-toolbar">
        <el-select v-model="dictType" placeholder="全部字典类型" clearable style="width: 240px" @change="load">
          <el-option v-for="opt in typeOptions" :key="opt.value" :label="opt.label" :value="opt.value" />
        </el-select>
        <el-button type="primary" @click="load">刷新</el-button>
        <div class="spacer" />
        <el-button type="primary" plain @click="openCreate">
          <el-icon><Plus /></el-icon>新增字典项
        </el-button>
      </div>

      <el-table v-loading="loading" :data="rows" border stripe>
        <el-table-column label="字典类型" min-width="160">
          <template #default="{ row }">
            <el-tag size="small" effect="plain">{{ TYPE_LABEL[row.dict_type] ?? row.dict_type }}</el-tag>
            <span class="key">{{ row.dict_type }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="dict_key" label="字典键" min-width="120" />
        <el-table-column prop="dict_value" label="展示值" min-width="120" />
        <el-table-column prop="sort" label="排序" width="80" />
        <el-table-column prop="remark" label="备注" min-width="200" show-overflow-tooltip />
        <el-table-column label="操作" width="140" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="openEdit(row)">编辑</el-button>
            <el-button link type="danger" @click="remove(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

    <el-dialog v-model="dialogVisible" :title="editingId === null ? '新增字典项' : '编辑字典项'" width="480px" destroy-on-close>
      <el-form ref="formRef" :model="form" :rules="rules" label-width="88px">
        <el-form-item label="字典类型" prop="dict_type">
          <el-input v-model="form.dict_type" :disabled="editingId !== null" placeholder="如 ticket_group" />
        </el-form-item>
        <el-form-item label="字典键" prop="dict_key">
          <el-input v-model="form.dict_key" :disabled="editingId !== null" placeholder="如 desk" />
        </el-form-item>
        <el-form-item label="展示值" prop="dict_value">
          <el-input v-model="form.dict_value" placeholder="如 桌面终端" />
        </el-form-item>
        <el-form-item label="排序">
          <el-input-number v-model="form.sort" :min="0" :max="999" />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="form.remark" type="textarea" :rows="2" maxlength="200" show-word-limit />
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

.key {
  color: var(--sd-text-sub);
  font-size: 11px;
  margin-left: 6px;
}
</style>

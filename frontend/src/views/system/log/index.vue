<script setup lang="ts">
import { onMounted, reactive } from 'vue'

import { systemApi } from '@/api/system'
import type { OpLogItem } from '@/api/types'
import { usePagination } from '@/composables/usePagination'
import { formatTime } from '@/utils/format'

const MODULE_OPTIONS = [
  { value: 'auth', label: '认证' },
  { value: 'system:user', label: '用户管理' },
  { value: 'system:role', label: '角色权限' },
  { value: 'system:dict', label: '数据字典' },
]

const filters = reactive({ module: '' as string, username: '' })

const { page, pageSize, total, rows, loading, load, reset } = usePagination<OpLogItem>((p, size) =>
  systemApi.listLogs({
    page: p,
    page_size: size,
    module: filters.module || undefined,
    username: filters.username || undefined,
  }),
)

onMounted(load)

function detailText(detail: Record<string, unknown> | null): string {
  if (!detail) return '—'
  return Object.entries(detail)
    .map(([k, v]) => `${k}=${String(v)}`)
    .join('，')
}
</script>

<template>
  <div class="sd-page">
    <el-card shadow="never" class="sd-card">
      <div class="sd-toolbar">
        <el-select v-model="filters.module" placeholder="全部模块" clearable style="width: 170px">
          <el-option v-for="m in MODULE_OPTIONS" :key="m.value" :label="m.label" :value="m.value" />
        </el-select>
        <el-input
          v-model="filters.username"
          placeholder="操作人登录名"
          clearable
          style="width: 200px"
          @keyup.enter="reset"
        />
        <el-button type="primary" @click="reset">查询</el-button>
        <el-button
          @click="
            () => {
              filters.module = ''
              filters.username = ''
              reset()
            }
          "
        >
          重置
        </el-button>
      </div>

      <el-alert
        type="info"
        :closable="false"
        show-icon
        title="写操作全部留痕：谁、在哪个模块、对哪个对象做了什么。变更明细里的姓名/工号已按红线要求打码。"
        class="tip"
      />

      <el-table v-loading="loading" :data="rows" border stripe>
        <el-table-column prop="id" label="ID" width="80" />
        <el-table-column prop="username" label="操作人" width="120" />
        <el-table-column prop="module" label="模块" width="140" />
        <el-table-column prop="action" label="动作" width="150" />
        <el-table-column prop="target" label="对象" min-width="140" />
        <el-table-column label="明细" min-width="220" show-overflow-tooltip>
          <template #default="{ row }">{{ detailText(row.detail) }}</template>
        </el-table-column>
        <el-table-column prop="ip" label="IP" width="130" />
        <el-table-column label="时间" width="150">
          <template #default="{ row }">{{ formatTime(row.create_at) }}</template>
        </el-table-column>
      </el-table>

      <div class="sd-pager">
        <el-pagination
          v-model:current-page="page"
          v-model:page-size="pageSize"
          :total="total"
          :page-sizes="[20, 50, 100]"
          layout="total, sizes, prev, pager, next, jumper"
          @current-change="load"
          @size-change="reset"
        />
      </div>
    </el-card>
  </div>
</template>

<style scoped>
.tip {
  margin-bottom: 12px;
}
</style>

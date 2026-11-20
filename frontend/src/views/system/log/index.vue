<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'

import { systemApi } from '@/api/system'
import type { OpLogItem, OpLogModule } from '@/api/types'
import { usePagination } from '@/composables/usePagination'
import { restoreView, watchPersisted } from '@/composables/usePersistedView'
import { formatTime } from '@/utils/format'

/**
 * 模块中文名。写日志的地方分散在各 Service，module 值不统一（业务模块用短名
 * `kb`/`ticket`，系统模块用 `system:user` 这类权限码），这里只做展示映射；
 * 下拉选项本身由 /system/logs/modules 按库里实际出现过的值下发，
 * 新增模块即使忘了改这里也只会显示原始值，不会筛不出来。
 */
const MODULE_LABELS: Record<string, string> = {
  auth: '登录认证',
  ticket: '工单',
  faq: 'FAQ',
  kb: '知识库',
  eval: '问答评估',
  agent: '智能体',
  model: '模型服务',
  chat: '问答会话',
  'system:user': '用户管理',
  'system:role': '角色权限',
  'system:dict': '数据字典',
}

const filters = reactive(restoreView('log-filters', { module: '' as string, username: '' }))
watchPersisted('log-filters', filters)
const moduleOptions = ref<OpLogModule[]>([])

const { page, pageSize, total, rows, loading, load, reset } = usePagination<OpLogItem>((p, size) =>
  systemApi.listLogs({
    page: p,
    page_size: size,
    module: filters.module || undefined,
    username: filters.username || undefined,
  }),
)

function moduleLabel(module: string): string {
  return MODULE_LABELS[module] ?? module
}

onMounted(async () => {
  load()
  try {
    moduleOptions.value = await systemApi.listLogModules()
  } catch {
    // 下拉拿不到不影响看日志，模块列本身已经显示了原始值
    moduleOptions.value = []
  }
})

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
        <el-select v-model="filters.module" placeholder="全部模块" clearable style="width: 190px">
          <el-option
            v-for="m in moduleOptions"
            :key="m.module"
            :label="`${moduleLabel(m.module)}（${m.total}）`"
            :value="m.module"
          />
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
        <el-table-column prop="module" label="模块" width="140">
          <template #default="{ row }">{{ moduleLabel(row.module) }}</template>
        </el-table-column>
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

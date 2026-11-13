<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'

import { ticketApi, type TicketDetail, type TicketItem } from '@/api/ticket'
import { usePagination } from '@/composables/usePagination'
import { formatTime } from '@/utils/format'

const STATUS_LABEL: Record<string, string> = {
  replied: '已回复',
  reviewing: '待复核',
  closed: '已关闭',
}

const filters = reactive({ status: 'reviewing' as string | undefined, keyword: '' })

const { page, pageSize, total, rows, loading, load, reset } = usePagination<TicketItem>((p, size) =>
  ticketApi.list({
    page: p,
    page_size: size,
    status: filters.status,
    keyword: filters.keyword || undefined,
  }),
)

onMounted(load)

// ---------------- 回填 ----------------
const dialogVisible = ref(false)
const detail = ref<TicketDetail | null>(null)
const detailLoading = ref(false)
const submitting = ref(false)
const current = ref<TicketItem | null>(null)

const form = reactive({
  effective: true,
  reason: '',
  note: '',
  faqCandidate: false,
})

const lastReply = ref<string | null>(null)

async function open(row: TicketItem): Promise<void> {
  current.value = row
  detail.value = null
  lastReply.value = null
  form.effective = true
  form.reason = ''
  form.note = ''
  form.faqCandidate = false
  dialogVisible.value = true
  detailLoading.value = true
  try {
    detail.value = await ticketApi.detail(row.id)
    const replies = detail.value.events.filter((e) => e.action === 'reply')
    lastReply.value = replies.length ? (replies[replies.length - 1].summary ?? null) : null
  } finally {
    detailLoading.value = false
  }
}

async function submit(): Promise<void> {
  if (!current.value) return
  if (!form.effective && !form.reason.trim()) {
    ElMessage.warning('判定无效时必须填写原因')
    return
  }
  submitting.value = true
  try {
    await ticketApi.effectiveness(current.value.id, {
      effective: form.effective,
      reason: form.effective ? undefined : form.reason,
      note: form.note || undefined,
      faq_candidate: form.faqCandidate,
    })
    ElMessage.success(form.effective ? '已回填有效并关闭' : '已标记无效并关闭')
    dialogVisible.value = false
    await load()
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <div class="sd-page">
    <el-card shadow="never" class="sd-card">
      <div class="sd-toolbar">
        <el-select v-model="filters.status" placeholder="全部状态" clearable style="width: 140px">
          <el-option v-for="(label, key) in STATUS_LABEL" :key="key" :label="label" :value="key" />
        </el-select>
        <el-input
          v-model="filters.keyword"
          placeholder="标题 / 工单号"
          clearable
          style="width: 200px"
          @keyup.enter="reset"
        />
        <el-button type="primary" @click="reset">查询</el-button>
        <el-button
          @click="
            () => {
              filters.status = 'reviewing'
              filters.keyword = ''
              reset()
            }
          "
        >
          只看待复核
        </el-button>
      </div>

      <el-alert
        type="info"
        :closable="false"
        show-icon
        title="二线回填是「已解决」的唯一判定来源：系统不自动判定有效，无效必须写明原因（用于 badcase 分类）。"
        class="tip"
      />

      <el-table v-loading="loading" :data="rows" border stripe>
        <el-table-column prop="ticket_no" label="工单号" width="160" />
        <el-table-column prop="title" label="标题" min-width="220" show-overflow-tooltip />
        <el-table-column prop="group_name" label="专业组" width="110" />
        <el-table-column label="类型" width="90">
          <template #default="{ row }">
            <el-tag v-if="row.is_permission === 1" type="danger" size="small" effect="plain">权限类</el-tag>
            <span v-else class="muted">普通</span>
          </template>
        </el-table-column>
        <el-table-column prop="assignee_name" label="处理人" width="100">
          <template #default="{ row }">{{ row.assignee_name ?? '—' }}</template>
        </el-table-column>
        <el-table-column label="状态" width="100">
          <template #default="{ row }">
            <el-tag :type="row.status === 'reviewing' ? 'warning' : 'info'" size="small">
              {{ STATUS_LABEL[row.status] ?? row.status }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="提交复核时间" width="150">
          <template #default="{ row }">{{ formatTime(row.create_at) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="120" fixed="right">
          <template #default="{ row }">
            <el-button
              v-if="row.status === 'reviewing' || row.status === 'replied'"
              link
              type="primary"
              @click="open(row)"
            >
              有效性回填
            </el-button>
            <span v-else class="muted">已闭环</span>
          </template>
        </el-table-column>
      </el-table>

      <div class="sd-pager">
        <el-pagination
          v-model:current-page="page"
          v-model:page-size="pageSize"
          :total="total"
          :page-sizes="[10, 20, 50]"
          layout="total, sizes, prev, pager, next"
          @current-change="load"
          @size-change="reset"
        />
      </div>
    </el-card>

    <el-dialog v-model="dialogVisible" title="二线有效性回填" width="560px" destroy-on-close>
      <el-skeleton v-if="detailLoading" :rows="4" animated />
      <template v-else-if="detail">
        <el-descriptions :column="2" border size="small" class="desc">
          <el-descriptions-item label="工单号">{{ detail.ticket_no }}</el-descriptions-item>
          <el-descriptions-item label="专业组">{{ detail.group_name }}</el-descriptions-item>
          <el-descriptions-item label="标题" :span="2">{{ detail.title }}</el-descriptions-item>
          <el-descriptions-item label="描述" :span="2">{{ detail.description || '—' }}</el-descriptions-item>
          <el-descriptions-item label="处理人">{{ detail.assignee_name ?? '—' }}</el-descriptions-item>
          <el-descriptions-item label="提单人">{{ detail.reporter_name ?? '—' }}</el-descriptions-item>
        </el-descriptions>

        <div class="reply-block">
          <div class="reply-title">一线回复（按历史方案）</div>
          <div class="reply-body">{{ lastReply || '（无回复记录）' }}</div>
        </div>

        <el-form label-width="90px">
          <el-form-item label="处理结果">
            <el-radio-group v-model="form.effective">
              <el-radio :value="true">有效，问题已解决</el-radio>
              <el-radio :value="false">无效，需重新处理</el-radio>
            </el-radio-group>
          </el-form-item>
          <el-form-item v-if="!form.effective" label="无效原因" required>
            <el-select v-model="form.reason" placeholder="选择/填写原因" filterable allow-create style="width: 100%">
              <el-option label="方案与现象不符" value="方案与现象不符" />
              <el-option label="知识库缺文档" value="知识库缺文档" />
              <el-option label="分组标错" value="分组标错" />
              <el-option label="权限类误判" value="权限类误判" />
              <el-option label="用户操作问题" value="用户操作问题" />
            </el-select>
          </el-form-item>
          <el-form-item label="复核备注">
            <el-input v-model="form.note" type="textarea" :rows="2" maxlength="500" placeholder="选填" />
          </el-form-item>
          <el-form-item label="FAQ 沉淀">
            <el-checkbox v-model="form.faqCandidate" :disabled="!form.effective">
              建议沉淀为 FAQ 候选（有效时才可勾选）
            </el-checkbox>
          </el-form-item>
        </el-form>
      </template>

      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submit">提交并关闭工单</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.tip {
  margin-bottom: 12px;
}

.muted {
  color: var(--sd-text-sub);
  font-size: 12px;
}

.desc {
  margin-bottom: 14px;
}

.reply-block {
  background: var(--sd-bg);
  border-radius: var(--sd-radius);
  padding: 10px 12px;
  margin-bottom: 14px;
}

.reply-title {
  font-size: 12px;
  color: var(--sd-text-sub);
  margin-bottom: 4px;
}

.reply-body {
  font-size: 13px;
  line-height: 1.7;
}
</style>

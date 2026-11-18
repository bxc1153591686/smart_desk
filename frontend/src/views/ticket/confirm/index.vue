<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'

import { ticketApi, type TicketDetail, type TicketItem } from '@/api/ticket'
import { usePagination } from '@/composables/usePagination'
import { useUserStore } from '@/stores/user'
import { formatTime } from '@/utils/format'

const STATUS_LABEL: Record<string, string> = {
  pending: '待分派',
  assigned: '已分派',
  processing: '处理中',
  pending_confirm: '待我确认',
  closed: '已关闭',
}
const STATUS_TAG: Record<string, 'info' | 'warning' | 'primary' | 'success'> = {
  pending: 'info',
  assigned: 'warning',
  processing: 'warning',
  pending_confirm: 'primary',
  closed: 'success',
}

const userStore = useUserStore()

// 默认停在「待我确认」：报单人进来第一眼就是需要自己验收的单
const filters = reactive({ status: 'pending_confirm' as string, keyword: '' })

const { page, pageSize, total, rows, loading, load, reset } = usePagination<TicketItem>((p, size) =>
  ticketApi.list({
    page: p,
    page_size: size,
    status: filters.status || undefined,
    keyword: filters.keyword || undefined,
  }),
)

onMounted(load)

// ---------------- 验收 ----------------
const confirmVisible = ref(false)
const confirmLoading = ref(false)
const detail = ref<TicketDetail | null>(null)
const detailLoading = ref(false)
const current = ref<TicketItem | null>(null)
const form = reactive({ effective: true, reason: '', note: '', faqCandidate: false })

async function openConfirm(row: TicketItem): Promise<void> {
  current.value = row
  detail.value = null
  form.effective = true
  form.reason = ''
  form.note = ''
  form.faqCandidate = false
  confirmVisible.value = true
  detailLoading.value = true
  try {
    detail.value = await ticketApi.detail(row.id)
  } finally {
    detailLoading.value = false
  }
}

// 「详情」和「去验收」共用同一个弹窗，只是详情不强制要填验收结果
function openConfirmForDetail(row: TicketItem): void {
  void openConfirm(row)
}

// 处理人最后一条回复，作为验收依据展示
const lastReplyText = computed(() => {
  const replies = detail.value?.events.filter((e) => e.action === 'reply') ?? []
  return replies.length ? replies[replies.length - 1].summary ?? null : null
})

async function submitConfirm(): Promise<void> {
  if (!current.value) return
  if (!form.effective && !form.reason.trim()) {
    ElMessage.warning('反馈未解决时必须填写原因，方便处理人按反馈重做')
    return
  }
  confirmLoading.value = true
  try {
    await ticketApi.confirm(current.value.id, {
      effective: form.effective,
      reason: form.effective ? undefined : form.reason,
      note: form.note || undefined,
      faq_candidate: form.faqCandidate,
    })
    ElMessage.success(form.effective ? '已确认解决，工单闭环' : '已反馈未解决，退回原处理人重做')
    confirmVisible.value = false
    await reset()
  } finally {
    confirmLoading.value = false
  }
}

// ---------------- 提单 ----------------
const createVisible = ref(false)
const createLoading = ref(false)
const createForm = reactive({ title: '', description: '', reporter_campus: '' })

function openCreate(): void {
  createForm.title = ''
  createForm.description = ''
  createForm.reporter_campus = ''
  createVisible.value = true
}

async function submitCreate(): Promise<void> {
  if (!createForm.title.trim()) {
    ElMessage.warning('请填写工单标题')
    return
  }
  createLoading.value = true
  try {
    await ticketApi.create({
      title: createForm.title.trim(),
      description: createForm.description || undefined,
      reporter_campus: createForm.reporter_campus || undefined,
    })
    ElMessage.success('报修单已提交，服务台会尽快分派处理人')
    createVisible.value = false
    filters.status = 'pending'
    await reset()
  } finally {
    createLoading.value = false
  }
}
</script>

<template>
  <div class="sd-page">
    <el-card shadow="never" class="sd-card">
      <div class="sd-toolbar">
        <el-radio-group v-model="filters.status" @change="reset">
          <el-radio-button value="pending_confirm">待我确认</el-radio-button>
          <el-radio-button value="pending">待分派</el-radio-button>
          <el-radio-button value="assigned">处理中</el-radio-button>
          <el-radio-button value="closed">已闭环</el-radio-button>
        </el-radio-group>
        <el-input
          v-model="filters.keyword"
          placeholder="搜索工单号 / 标题"
          clearable
          style="width: 220px"
          @keyup.enter="reset"
        />
        <el-button type="primary" @click="reset">查询</el-button>
        <el-button type="success" @click="openCreate">我要报修</el-button>
      </div>

      <el-alert
        type="info"
        :closable="false"
        show-icon
        title="只有你能验收自己提交的工单：服务台分派、工程师处理后会回到这里。确认解决即闭环；反馈未解决会带你的说明退回原工程师重做。"
        class="tip"
      />

      <el-table :data="rows" v-loading="loading" stripe border>
        <el-table-column prop="ticket_no" label="工单号" width="150" />
        <el-table-column prop="title" label="标题" min-width="180" show-overflow-tooltip />
        <el-table-column prop="group_name" label="专业组" width="110" />
        <el-table-column label="状态" width="120">
          <template #default="{ row }">
            <el-tag :type="STATUS_TAG[row.status] || 'info'" size="small">
              {{ STATUS_LABEL[row.status] || row.status }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="提单时间" width="150">
          <template #default="{ row }">{{ formatTime(row.create_at) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="180" fixed="right">
          <template #default="{ row }">
            <el-button
              v-if="row.status === 'pending_confirm'"
              link
              type="primary"
              @click="openConfirm(row)"
            >
              去验收
            </el-button>
            <el-button link @click="openConfirmForDetail(row)">详情</el-button>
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

    <!-- 验收 / 详情 -->
    <el-dialog
      v-model="confirmVisible"
      :title="detail && detail.status === 'pending_confirm' ? '验收处理方案' : '工单详情'"
      width="600px"
      destroy-on-close
    >
      <el-skeleton v-if="detailLoading" :rows="5" animated />
      <template v-else-if="detail">
        <el-descriptions :column="2" border size="small" class="desc">
          <el-descriptions-item label="工单号">{{ detail.ticket_no }}</el-descriptions-item>
          <el-descriptions-item label="专业组">{{ detail.group_name }}</el-descriptions-item>
          <el-descriptions-item label="标题" :span="2">{{ detail.title }}</el-descriptions-item>
          <el-descriptions-item label="描述" :span="2">{{ detail.description || '—' }}</el-descriptions-item>
          <el-descriptions-item label="处理人">{{ detail.assignee_name ?? '—' }}</el-descriptions-item>
          <el-descriptions-item label="提单时间">{{ formatTime(detail.create_at) }}</el-descriptions-item>
        </el-descriptions>

        <div class="reply-block">
          <div class="reply-title">处理人回复</div>
          <div class="reply-body">{{ lastReplyText || '（处理人尚未填写回复）' }}</div>
        </div>

        <el-form v-if="detail.status === 'pending_confirm'" label-width="96px" class="confirm-form">
          <el-form-item label="验收结果">
            <el-radio-group v-model="form.effective">
              <el-radio :value="true">已解决，确认闭环</el-radio>
              <el-radio :value="false">未解决，退回重做</el-radio>
            </el-radio-group>
          </el-form-item>
          <el-form-item v-if="!form.effective" label="反馈说明" required>
            <el-select
              v-model="form.reason"
              placeholder="选择或填写具体问题"
              filterable
              allow-create
              style="width: 100%"
            >
              <el-option label="问题依旧，没有改善" value="问题依旧，没有改善" />
              <el-option label="只解决了一部分" value="只解决了一部分" />
              <el-option label="按方案操作后报新错" value="按方案操作后报新错" />
              <el-option label="处理人未联系我核实" value="处理人未联系我核实" />
            </el-select>
          </el-form-item>
          <el-form-item label="补充说明">
            <el-input v-model="form.note" type="textarea" :rows="2" maxlength="500" placeholder="选填，可补充现场现象" />
          </el-form-item>
          <el-form-item label="FAQ 沉淀">
            <el-checkbox v-model="form.faqCandidate" :disabled="!form.effective">
              建议把该方案沉淀为 FAQ 候选（仅确认解决时可勾选）
            </el-checkbox>
          </el-form-item>
        </el-form>
      </template>

      <template #footer>
        <el-button @click="confirmVisible = false">关闭</el-button>
        <el-button
          v-if="detail && detail.status === 'pending_confirm'"
          type="primary"
          :loading="confirmLoading"
          @click="submitConfirm"
        >
          提交验收
        </el-button>
      </template>
    </el-dialog>

    <!-- 提单 -->
    <el-dialog v-model="createVisible" title="我要报修" width="560px" destroy-on-close>
      <el-form label-width="90px">
        <el-form-item label="标题" required>
          <el-input v-model="createForm.title" maxlength="200" placeholder="一句话说明问题，如：打印机无法连接" />
        </el-form-item>
        <el-form-item label="问题描述">
          <el-input
            v-model="createForm.description"
            type="textarea"
            :rows="4"
            placeholder="补充现象、发生时间、影响范围，便于准确分派"
          />
        </el-form-item>
        <el-form-item label="所在园区">
          <el-select v-model="createForm.reporter_campus" placeholder="选填" clearable style="width: 100%">
            <el-option label="总部园区" value="HQ" />
            <el-option label="东区园区" value="EAST" />
            <el-option label="西区园区" value="WEST" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createVisible = false">取消</el-button>
        <el-button type="primary" :loading="createLoading" @click="submitCreate">提交报修单</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.tip {
  margin-bottom: 12px;
}

.desc {
  margin-bottom: 14px;
}

.reply-block {
  border: 1px solid var(--sd-border);
  border-radius: 6px;
  padding: 10px 12px;
  margin-bottom: 14px;
  background: var(--sd-bg);
}

.reply-title {
  font-size: 13px;
  font-weight: 600;
  color: var(--sd-primary);
  margin-bottom: 4px;
}

.reply-body {
  font-size: 13px;
  line-height: 1.7;
  white-space: pre-wrap;
}

.confirm-form {
  margin-top: 4px;
}
</style>

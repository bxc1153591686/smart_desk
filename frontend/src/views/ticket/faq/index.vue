<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'

import { restoreValue, restoreView, watchPersisted } from '@/composables/usePersistedView'
import { useTicketSync } from '@/composables/useTicketSync'

import {
  faqApi,
  type FaqCandidate,
  type FaqEntry,
  type FaqVersion,
  type FaqVersionDiff,
} from '@/api/faq'
import { usePagination } from '@/composables/usePagination'
import { useUserStore } from '@/stores/user'
import { formatTime } from '@/utils/format'

const userStore = useUserStore()
const canManage = userStore.hasPerm('faq:manage')

const STATUS_LABEL: Record<string, string> = {
  pending: '待复核',
  approved: '已生效',
  rejected: '已驳回',
}
const STATUS_TAG: Record<string, 'warning' | 'success' | 'info'> = {
  pending: 'warning',
  approved: 'success',
  rejected: 'info',
}

const VALID_FAQ_TABS = ['entries', 'candidates', 'versions'] as const
type FaqTab = (typeof VALID_FAQ_TABS)[number]
// 切走再回来 / F5 停在上次看的标签（按账号隔离），避免复核到一半跳回常见问题库
const savedTab = restoreValue<FaqTab>('faq-tab', 'entries')
const tab = ref<FaqTab>(VALID_FAQ_TABS.includes(savedTab as FaqTab) ? savedTab : 'entries')
watchPersisted('faq-tab', tab)

// ---------------- 候选列表 ----------------
const filters = reactive(restoreView('faq-filters', { status: 'pending' as string | undefined, keyword: '' }))
watchPersisted('faq-filters', filters)

const {
  page,
  pageSize,
  total,
  rows,
  loading,
  load,
  reset,
} = usePagination<FaqCandidate>((p, size) =>
  faqApi.candidates({
    page: p,
    page_size: size,
    status: filters.status,
    keyword: filters.keyword || undefined,
  }),
)

// 角标取真实待复核总数：只看当前页会漏（分页时最容易骗人）
const pendingTotal = ref(0)

async function refreshPending(): Promise<void> {
  const res = await faqApi.candidates({ page: 1, page_size: 1, status: 'pending' })
  pendingTotal.value = res.total
}

// 其它登录位闭环/复核候选后，列表与角标自动刷新
useTicketSync(async () => {
  await Promise.all([load(), refreshPending()])
})

// ---------------- 生效 / 驳回 ----------------
const confirmVisible = ref(false)
const rejectVisible = ref(false)
const submitting = ref(false)
const current = ref<FaqCandidate | null>(null)

const confirmForm = reactive({
  title: '',
  content: '',
  docKey: undefined as string | undefined,
  remark: '',
})

const rejectRemark = ref('')
const entryOptions = ref<FaqEntry[]>([])

async function openConfirm(row: FaqCandidate): Promise<void> {
  current.value = row
  confirmForm.title = row.title
  confirmForm.content = row.content
  confirmForm.docKey = undefined
  confirmForm.remark = ''
  confirmVisible.value = true
  // 归入既有条目要能看到现有标题，否则 doc_key 对人不可读
  const res = await faqApi.entries({ page: 1, page_size: 100 })
  entryOptions.value = res.items
}

async function doConfirm(): Promise<void> {
  if (!current.value) return
  if (!confirmForm.title.trim() || !confirmForm.content.trim()) {
    ElMessage.warning('标题与内容不能为空')
    return
  }
  submitting.value = true
  try {
    const version = await faqApi.confirm(current.value.id, {
      title: confirmForm.title,
      content: confirmForm.content,
      doc_key: confirmForm.docKey,
      remark: confirmForm.remark || undefined,
    })
    ElMessage.success(`已生效：${version.doc_key} v${version.version_no}`)
    confirmVisible.value = false
    // 复核生效会新生成一条 FAQ 条目：候选列表、角标、常见问题库三处都要刷新。
    // 此前漏了 entries，切到「常见问题库」看到的是挂载时的旧数据，必须 F5。
    // 条目按生效时间倒序，新条目在第一页最前；清空选中让 loadEntries 自动选中它，
    // 右侧详情也随之显示刚生效的条目。
    entryPage.value = 1
    selected.value = null
    await Promise.all([load(), refreshPending(), loadEntries()])
  } finally {
    submitting.value = false
  }
}

function openReject(row: FaqCandidate): void {
  current.value = row
  rejectRemark.value = ''
  rejectVisible.value = true
}

async function doReject(): Promise<void> {
  if (!current.value) return
  if (!rejectRemark.value.trim()) {
    ElMessage.warning('驳回原因必填')
    return
  }
  submitting.value = true
  try {
    await faqApi.reject(current.value.id, rejectRemark.value)
    ElMessage.success('已驳回')
    rejectVisible.value = false
    await Promise.all([load(), refreshPending()])
  } finally {
    submitting.value = false
  }
}

// ---------------- 常见问题库（手工增删改 + 全文搜索） ----------------
const entryKeyword = ref('')
const entryDialogVisible = ref(false)
const entryEditing = ref<string | null>(null)
const entryForm = reactive({ title: '', content: '' })
const entrySaving = ref(false)

function openCreateEntry(): void {
  entryEditing.value = null
  entryForm.title = ''
  entryForm.content = ''
  entryDialogVisible.value = true
}

function openEditEntry(row: FaqEntry): void {
  entryEditing.value = row.doc_key
  entryForm.title = row.title
  entryForm.content = row.content
  entryDialogVisible.value = true
}

async function saveEntry(): Promise<void> {
  if (!entryForm.title.trim() || !entryForm.content.trim()) {
    ElMessage.warning('标题与内容不能为空')
    return
  }
  entrySaving.value = true
  try {
    const saved = entryEditing.value
      ? await faqApi.updateEntry(entryEditing.value, {
          title: entryForm.title.trim(), content: entryForm.content.trim(),
        })
      : await faqApi.createEntry({
          title: entryForm.title.trim(), content: entryForm.content.trim(),
        })
    ElMessage.success(
      entryEditing.value ? `已更新为 v${saved.latest_version}，旧版本保留` : 'FAQ 已生效，问答可检索',
    )
    entryDialogVisible.value = false
    await loadEntries()
    if (selected.value?.doc_key === saved.doc_key) await selectEntry(saved)
  } finally {
    entrySaving.value = false
  }
}

async function removeEntry(row: FaqEntry): Promise<void> {
  try {
    await ElMessageBox.confirm(
      `下架「${row.title}」？全部 ${row.latest_version} 个版本不再被问答检索，历史版本仍可审计。`,
      '确认下架',
      { type: 'warning', confirmButtonText: '下架', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  await faqApi.deleteEntry(row.doc_key)
  ElMessage.success('已下架')
  if (selected.value?.doc_key === row.doc_key) {
    selected.value = null
    versions.value = []
  }
  await loadEntries()
}

async function loadEntryPage(): Promise<void> {
  await loadEntries()
}

// ---------------- 版本库 ----------------

const entries = ref<FaqEntry[]>([])
const entriesLoading = ref(false)
const entryPage = ref(1)
const entryTotal = ref(0)

const selected = ref<FaqEntry | null>(null)
const versions = ref<FaqVersion[]>([])
const versionsLoading = ref(false)

const compareVisible = ref(false)
const compareLoading = ref(false)
const diff = ref<FaqVersionDiff | null>(null)
const baseNo = ref<number>()
const targetNo = ref<number>()

async function loadEntries(): Promise<void> {
  entriesLoading.value = true
  try {
    const res = await faqApi.entries({
      page: entryPage.value,
      page_size: 10,
      keyword: entryKeyword.value || undefined,
    })
    entries.value = res.items
    entryTotal.value = res.total
    // 搜索/翻页后结果集变了：选中项可能已被过滤掉，需要重新定位，避免右侧显示过期数据
    if (!res.items.length) {
      // 新结果为空，清空右侧详情
      selected.value = null
      versions.value = []
    } else if (!selected.value || !res.items.some((e) => e.doc_key === selected.value?.doc_key)) {
      // 没有选中项、或原选中项已不在新结果里，自动选中第一条
      await selectEntry(res.items[0])
    }
  } finally {
    entriesLoading.value = false
  }
}

async function selectEntry(entry: FaqEntry): Promise<void> {
  selected.value = entry
  versionsLoading.value = true
  try {
    versions.value = await faqApi.versions(entry.doc_key)
    // 默认拿最新两版做对比：v2 vs v1，不足两版则空
    baseNo.value = versions.value[1]?.version_no
    targetNo.value = versions.value[0]?.version_no
  } finally {
    versionsLoading.value = false
  }
}

async function openCompare(): Promise<void> {
  if (!selected.value) return
  if (!baseNo.value || !targetNo.value) {
    ElMessage.warning('至少需要两个版本才能对比')
    return
  }
  if (baseNo.value === targetNo.value) {
    ElMessage.warning('基准版本与对比版本不能相同')
    return
  }
  compareVisible.value = true
  compareLoading.value = true
  diff.value = null
  try {
    diff.value = await faqApi.compare(selected.value.doc_key, baseNo.value, targetNo.value)
  } finally {
    compareLoading.value = false
  }
}

function diffClass(line: string): string {
  if (line.startsWith('+++') || line.startsWith('---')) return 'meta'
  if (line.startsWith('@@')) return 'hunk'
  if (line.startsWith('+')) return 'add'
  if (line.startsWith('-')) return 'del'
  return 'ctx'
}

function switchTab(name: string | number): void {
  if ((name === 'versions' || name === 'entries') && !entries.value.length) {
    void loadEntries()
  }
}

function searchEntries(): void {
  entryPage.value = 1
  void loadEntries()
}

onMounted(async () => {
  await Promise.all([load(), refreshPending(), loadEntries()])
})
</script>

<template>
  <div class="sd-page">
    <el-tabs v-model="tab" class="sd-tabs" @tab-change="switchTab">
      <!-- ============ 常见问题库 ============ -->
      <el-tab-pane label="常见问题库" name="entries">
        <div class="version-layout">
          <el-card shadow="never" class="sd-card entry-card">
            <div class="entry-head">
              <el-input
                v-model="entryKeyword"
                placeholder="搜索标题或正文"
                clearable
                size="small"
                @keyup.enter="searchEntries"
              />
              <el-button size="small" @click="searchEntries">搜索</el-button>
              <el-button v-if="canManage" type="primary" size="small" @click="openCreateEntry">
                新增
              </el-button>
            </div>
            <div v-loading="entriesLoading" class="entry-list">
              <div
                v-for="e in entries"
                :key="e.doc_key"
                class="entry-item"
                :class="{ active: selected?.doc_key === e.doc_key }"
                @click="selectEntry(e)"
              >
                <div class="entry-title">{{ e.title }}</div>
                <div class="entry-meta">
                  <el-tag size="small" effect="plain">v{{ e.latest_version }}</el-tag>
                  <el-tag size="small" :type="e.source === 'manual' ? 'success' : 'info'" effect="plain">
                    {{ e.source === 'manual' ? '手工维护' : '工单沉淀' }}
                  </el-tag>
                  <span v-if="canManage" class="row-actions">
                    <el-button link size="small" @click.stop="openEditEntry(e)">编辑</el-button>
                    <el-button link size="small" type="danger" @click.stop="removeEntry(e)">下架</el-button>
                  </span>
                </div>
              </div>
              <el-empty
                v-if="!entriesLoading && !entries.length"
                :description="entryKeyword ? '没有匹配的 FAQ' : '暂无 FAQ，点「新增」维护第一条'"
                :image-size="70"
              />
            </div>
            <div class="sd-pager">
              <el-pagination
                v-model:current-page="entryPage"
                :total="entryTotal"
                :page-size="10"
                layout="prev, pager, next"
                small
                @current-change="loadEntryPage"
              />
            </div>
          </el-card>

          <el-card shadow="never" class="sd-card version-card">
            <template v-if="selected">
              <div class="version-head">
                <div>
                  <div class="version-title">{{ selected.title }}</div>
                  <div class="muted">{{ selected.doc_key }} · 现行 v{{ selected.latest_version }}</div>
                </div>
                <div class="version-actions">
                  <el-select v-model="baseNo" placeholder="基准版本" size="small" style="width: 110px">
                    <el-option
                      v-for="v in versions"
                      :key="`b-${v.version_no}`"
                      :label="`v${v.version_no}`"
                      :value="v.version_no"
                    />
                  </el-select>
                  <span class="muted">→</span>
                  <el-select v-model="targetNo" placeholder="对比版本" size="small" style="width: 110px">
                    <el-option
                      v-for="v in versions"
                      :key="`t-${v.version_no}`"
                      :label="`v${v.version_no}`"
                      :value="v.version_no"
                    />
                  </el-select>
                  <el-button type="primary" size="small" @click="openCompare">版本对比</el-button>
                </div>
              </div>
              <el-timeline v-loading="versionsLoading" class="timeline">
                <el-timeline-item
                  v-for="v in versions"
                  :key="v.id"
                  :timestamp="formatTime(v.effective_at)"
                  placement="top"
                  :type="v.version_no === selected.latest_version ? 'primary' : ''"
                >
                  <div class="ver-row">
                    <el-tag size="small">v{{ v.version_no }}</el-tag>
                    <span class="ver-title">{{ v.title }}</span>
                    <el-tag v-if="v.version_no === selected.latest_version" size="small" type="success" effect="plain">
                      现行
                    </el-tag>
                    <span class="muted">生效人 {{ v.created_by_name ?? '—' }}</span>
                  </div>
                  <div class="ver-body">{{ v.content }}</div>
                </el-timeline-item>
              </el-timeline>
            </template>
            <el-empty v-else description="从左侧选择一条 FAQ 查看版本历史" />
          </el-card>
        </div>
      </el-tab-pane>

      <!-- ============ 候选复核 ============ -->
      <el-tab-pane name="candidates">
        <template #label>
          <span>候选复核</span>
          <el-badge v-if="pendingTotal" :value="pendingTotal" class="tab-badge" />
        </template>

        <el-card shadow="never" class="sd-card">
          <div class="sd-toolbar">
            <el-select v-model="filters.status" placeholder="全部状态" clearable style="width: 140px">
              <el-option v-for="(label, key) in STATUS_LABEL" :key="key" :label="label" :value="key" />
            </el-select>
            <el-input
              v-model="filters.keyword"
              placeholder="标题 / 内容"
              clearable
              style="width: 200px"
              @keyup.enter="reset"
            />
            <el-button type="primary" @click="reset">查询</el-button>
          </div>

          <el-alert
            type="warning"
            :closable="false"
            show-icon
            title="工单有效闭环后自动生成候选、AI 整理成标准四段，主管复核才生效：生效即生成不可变版本快照，版本号只增不减；不需要沉淀的候选可驳回并留意见。"
            class="tip"
          />

          <el-table v-loading="loading" :data="rows" border stripe>
            <el-table-column prop="title" label="候选标题" min-width="240" show-overflow-tooltip />
            <el-table-column label="状态" width="100">
              <template #default="{ row }">
                <el-tag :type="STATUS_TAG[row.status] ?? 'info'" size="small">
                  {{ STATUS_LABEL[row.status] ?? row.status }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="起草人" width="100">
              <template #default="{ row }">
                <el-tag v-if="row.proposer_id == null" type="info" size="small">系统自动</el-tag>
                <span v-else>{{ row.proposer_name ?? '—' }}</span>
              </template>
            </el-table-column>
            <el-table-column label="来源" width="120">
              <template #default="{ row }">
                <el-tooltip
                  v-if="row.source_event_ids?.length"
                  :content="`${row.proposer_id == null ? '工单闭环自动生成，AI 整理；来源事件 ID：' : '来源事件 ID：'}${row.source_event_ids.join('、')}`"
                  placement="top"
                >
                  <span class="source-link">
                    {{ row.proposer_id == null ? '工单闭环 · ' : '' }}{{ row.source_event_ids.length }} 条
                  </span>
                </el-tooltip>
                <span v-else class="muted">
                  {{ row.proposer_id == null ? '系统生成' : '人工填报' }}
                </span>
              </template>
            </el-table-column>
            <el-table-column label="起草时间" width="150">
              <template #default="{ row }">{{ formatTime(row.create_at) }}</template>
            </el-table-column>
            <el-table-column label="复核意见" min-width="180" show-overflow-tooltip>
              <template #default="{ row }">
                <span :class="{ muted: !row.review_remark }">{{ row.review_remark || '—' }}</span>
              </template>
            </el-table-column>
            <el-table-column label="操作" width="150" fixed="right">
              <template #default="{ row }">
                <template v-if="row.status === 'pending'">
                  <el-button link type="primary" @click="openConfirm(row)">复核生效</el-button>
                  <el-button link type="danger" @click="openReject(row)">驳回</el-button>
                </template>
                <span v-else class="muted">
                  {{ row.reviewer_name ? `${row.reviewer_name} 已处理` : '已处理' }}
                </span>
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
      </el-tab-pane>

    </el-tabs>

    <!-- 手工新增 / 编辑 FAQ -->
    <el-dialog
      v-model="entryDialogVisible"
      :title="entryEditing ? '编辑 FAQ（生成新版本）' : '新增 FAQ'"
      width="640px"
      destroy-on-close
    >
      <el-alert
        type="info"
        :closable="false"
        show-icon
        title="手工录入直接生效并被知识问答检索，不需要候选复核；编辑会生成新版本，旧版本保留可对比。"
        class="tip"
      />
      <el-form label-width="70px">
        <el-form-item label="标题" required>
          <el-input v-model="entryForm.title" maxlength="200" show-word-limit placeholder="如：VPN 连接后无法访问内网系统" />
        </el-form-item>
        <el-form-item label="答案" required>
          <el-input
            v-model="entryForm.content"
            type="textarea"
            :rows="10"
            maxlength="4000"
            show-word-limit
            placeholder="写清适用条件、操作步骤与注意事项，便于问答直接引用"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="entryDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="entrySaving" @click="saveEntry">
          {{ entryEditing ? '保存为新版本' : '创建并生效' }}
        </el-button>
      </template>
    </el-dialog>

    <!-- 复核生效 -->
    <el-dialog v-model="confirmVisible" title="FAQ 候选复核生效" width="640px" destroy-on-close>
      <el-alert
        type="warning"
        :closable="false"
        show-icon
        title="生效后生成不可变版本快照；内容可在生效前修订，修订结果即为该版本终稿。"
        class="tip"
      />
      <div v-if="current" class="origin-block">
        <div class="origin-title">
          候选原文（起草人
          {{ current.proposer_id == null ? '系统自动（工单闭环）' : (current.proposer_name ?? '—') }}）
        </div>
        <div class="origin-body">{{ current.content }}</div>
      </div>
      <el-form label-width="90px">
        <el-form-item label="标题" required>
          <el-input v-model="confirmForm.title" maxlength="200" show-word-limit />
        </el-form-item>
        <el-form-item label="内容" required>
          <el-input v-model="confirmForm.content" type="textarea" :rows="7" maxlength="4000" show-word-limit />
        </el-form-item>
        <el-form-item label="归入条目">
          <el-select v-model="confirmForm.docKey" placeholder="留空 = 新建 FAQ 条目（v1）" clearable filterable style="width: 100%">
            <el-option
              v-for="e in entryOptions"
              :key="e.doc_key"
              :label="`${e.title}（v${e.latest_version}）`"
              :value="e.doc_key"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="复核意见">
          <el-input v-model="confirmForm.remark" type="textarea" :rows="2" maxlength="500" placeholder="选填，会记入候选与审计日志" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="confirmVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="doConfirm">确认生效</el-button>
      </template>
    </el-dialog>

    <!-- 驳回 -->
    <el-dialog v-model="rejectVisible" title="驳回 FAQ 候选" width="480px">
      <div v-if="current" class="origin-block">
        <div class="origin-title">{{ current.title }}</div>
        <div class="origin-body">{{ current.content }}</div>
      </div>
      <el-form label-width="80px">
        <el-form-item label="驳回原因" required>
          <el-input v-model="rejectRemark" type="textarea" :rows="3" maxlength="500" placeholder="写清为什么不能沉淀，便于留痕追溯" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="rejectVisible = false">取消</el-button>
        <el-button type="danger" :loading="submitting" @click="doReject">确认驳回</el-button>
      </template>
    </el-dialog>

    <!-- 版本对比 -->
    <el-dialog
      v-model="compareVisible"
      :title="diff ? `${diff.doc_key} · v${diff.base_version} → v${diff.target_version}` : '版本对比'"
      width="760px"
      draggable
    >
      <el-skeleton v-if="compareLoading" :rows="8" animated />
      <template v-else-if="diff">
        <div v-if="!diff.diff.length" class="muted">两个版本内容一致</div>
        <div v-else class="diff">
          <div v-for="(line, i) in diff.diff" :key="i" class="diff-line" :class="diffClass(line)">
            {{ line || ' ' }}
          </div>
        </div>
      </template>
      <template #footer>
        <el-button @click="compareVisible = false">关闭</el-button>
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

.source-link {
  color: var(--sd-primary, #409eff);
  font-size: 12px;
  cursor: help;
}

.tab-badge {
  margin-left: 6px;
  vertical-align: middle;
}

.origin-block {
  background: var(--sd-bg);
  border-radius: var(--sd-radius);
  padding: 10px 12px;
  margin-bottom: 14px;
}

.origin-title {
  font-size: 12px;
  color: var(--sd-text-sub);
  margin-bottom: 4px;
}

.origin-body {
  font-size: 13px;
  line-height: 1.7;
  white-space: pre-wrap;
  max-height: 120px;
  overflow: auto;
}

.version-layout {
  display: grid;
  grid-template-columns: 320px 1fr;
  gap: 12px;
  align-items: start;
}

.entry-head {
  display: flex;
  gap: 8px;
  margin-bottom: 10px;
}

.entry-list {
  min-height: 200px;
  max-height: 520px;
  overflow: auto;
}

.entry-item {
  padding: 10px 10px;
  border-radius: var(--sd-radius);
  border: 1px solid var(--sd-border);
  margin-bottom: 8px;
  cursor: pointer;
  transition: background 0.15s;
}

.entry-item:hover {
  background: var(--sd-bg);
}

.entry-item.active {
  border-color: var(--el-color-primary);
  background: var(--el-color-primary-light-9);
}

.entry-title {
  font-size: 13px;
  font-weight: 500;
  margin-bottom: 6px;
  line-height: 1.5;
}

.entry-meta {
  display: flex;
  align-items: center;
  gap: 8px;
}

.row-actions {
  margin-left: auto;
  display: inline-flex;
  gap: 2px;
}

.version-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 12px;
  padding-bottom: 12px;
  border-bottom: 1px solid var(--sd-border);
  margin-bottom: 16px;
}

.version-title {
  font-size: 15px;
  font-weight: 600;
  margin-bottom: 4px;
}

.version-actions {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
}

.timeline {
  padding-left: 4px;
  max-height: 520px;
  overflow: auto;
}

.ver-row {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 6px;
}

.ver-title {
  font-size: 13px;
  font-weight: 500;
}

.ver-body {
  font-size: 13px;
  line-height: 1.75;
  color: var(--sd-text-sub);
  white-space: pre-wrap;
  background: var(--sd-bg);
  border-radius: var(--sd-radius);
  padding: 8px 10px;
}

.diff {
  font-family: Consolas, 'Courier New', monospace;
  font-size: 12.5px;
  line-height: 1.7;
  border: 1px solid var(--sd-border);
  border-radius: var(--sd-radius);
  overflow: auto;
  max-height: 480px;
}

.diff-line {
  padding: 0 10px;
  white-space: pre-wrap;
  word-break: break-all;
}

.diff-line.add {
  background: #f0f9eb;
  color: #529b2e;
}

.diff-line.del {
  background: #fef0f0;
  color: #c45656;
}

.diff-line.hunk {
  background: #f4f4f5;
  color: #909399;
}

.diff-line.meta {
  color: #909399;
}

.diff-line.ctx {
  color: var(--sd-text);
}
</style>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'

import { restoreView, watchPersisted } from '@/composables/usePersistedView'

import {
  kbApi,
  type KbChunk,
  type KbDocument,
  type KbNameCheck,
  type KbSearchHit,
  type KbSearchResult,
  type KbStats,
} from '@/api/kb'
import { usePagination } from '@/composables/usePagination'
import { formatTime } from '@/utils/format'

const STATUS: Record<string, { label: string; type: 'success' | 'warning' | 'danger' }> = {
  ready: { label: '已入库', type: 'success' },
  pending: { label: '处理中', type: 'warning' },
  failed: { label: '失败', type: 'danger' },
  deleted: { label: '已删除', type: 'danger' },
}

const stats = ref<KbStats | null>(null)
const filters = reactive(restoreView('docs-filters', { status: undefined as string | undefined, keyword: '' }))
watchPersisted('docs-filters', filters)

const { page, pageSize, total, rows, loading, load, reset } = usePagination<KbDocument>(
  (p, size) =>
    kbApi.documents({
      page: p,
      page_size: size,
      status: filters.status,
      keyword: filters.keyword || undefined,
    }),
)

async function refreshStats(): Promise<void> {
  stats.value = await kbApi.stats()
}

onMounted(async () => {
  await Promise.all([load(), refreshStats()])
})

// ---------------- 上传 ----------------
const uploadVisible = ref(false)
const uploading = ref(false)
const uploadFile = ref<File | null>(null)
const uploadRemark = ref('')
const duplicateDoc = ref<KbNameCheck | null>(null)

async function pickFile(file: { raw?: File }): Promise<void> {
  uploadFile.value = file.raw ?? null
  duplicateDoc.value = null
  if (!uploadFile.value) return
  const checks = await kbApi.checkNames([uploadFile.value.name])
  duplicateDoc.value = checks[0]?.exists ? checks[0] : null
  if (duplicateDoc.value) {
    ElMessage.warning(`「${uploadFile.value.name}」已上传过（#${duplicateDoc.value.document_id}），请先删除旧文档或改名`)
  }
}

async function doUpload(): Promise<void> {
  if (!uploadFile.value) {
    ElMessage.warning('请先选择文件')
    return
  }
  if (duplicateDoc.value) {
    ElMessage.error(`「${uploadFile.value.name}」已上传过，不能重复入库；请删除旧文档或改名后重试`)
    return
  }
  uploading.value = true
  try {
    const doc = await kbApi.upload(uploadFile.value, uploadRemark.value || undefined)
    ElMessage.success(`已入库，共 ${doc.chunk_count} 个片段`)
    uploadVisible.value = false
    uploadFile.value = null
    uploadRemark.value = ''
    await Promise.all([reset(), refreshStats()])
  } finally {
    uploading.value = false
  }
}

// ---------------- 分块预览 ----------------
const chunkVisible = ref(false)
const chunkLoading = ref(false)
const chunkDoc = ref<KbDocument | null>(null)
const chunkRows = ref<KbChunk[]>([])
const chunkTotal = ref(0)
const chunkPage = ref(1)
const chunkParams = reactive({ size: 0, overlap: 0 })

async function openChunks(row: KbDocument): Promise<void> {
  chunkDoc.value = row
  chunkVisible.value = true
  chunkPage.value = 1
  await loadChunks()
}

async function loadChunks(): Promise<void> {
  if (!chunkDoc.value) return
  chunkLoading.value = true
  try {
    const res = await kbApi.chunks(chunkDoc.value.id, { page: chunkPage.value, page_size: 10 })
    chunkRows.value = res.items
    chunkTotal.value = res.total
    chunkParams.size = res.chunk_size
    chunkParams.overlap = res.chunk_overlap
  } finally {
    chunkLoading.value = false
  }
}

// ---------------- 重建索引 ----------------
const reindexVisible = ref(false)
const reindexing = ref(false)
const reindexDoc = ref<KbDocument | null>(null)
const reindexForm = reactive({ chunk_size: 500, chunk_overlap: 100 })

function openReindex(row: KbDocument): void {
  reindexDoc.value = row
  reindexForm.chunk_size = row.chunk_size ?? 500
  reindexForm.chunk_overlap = row.chunk_overlap ?? 100
  reindexVisible.value = true
}

async function doReindex(): Promise<void> {
  if (!reindexDoc.value) return
  if (reindexForm.chunk_overlap >= reindexForm.chunk_size) {
    ElMessage.warning('重叠必须小于块长，否则相邻片段几乎重复')
    return
  }
  reindexing.value = true
  try {
    const doc = await kbApi.reindex(reindexDoc.value.id, {
      chunk_size: reindexForm.chunk_size,
      chunk_overlap: reindexForm.chunk_overlap,
    })
    ElMessage.success(`已重建，共 ${doc.chunk_count} 个片段`)
    reindexVisible.value = false
    await Promise.all([load(), refreshStats()])
  } finally {
    reindexing.value = false
  }
}

async function remove(row: KbDocument): Promise<void> {
  await ElMessageBox.confirm(
    `删除后「${row.doc_name}」的 ${row.chunk_count} 个片段将同时从向量库移除，不再参与检索。`,
    '删除文档',
    { type: 'warning', confirmButtonText: '删除' },
  )
  await kbApi.remove(row.id)
  ElMessage.success('已删除，相关片段不再参与检索')
  await Promise.all([load(), refreshStats()])
}

// ---------------- 检索测试 ----------------
const query = ref('')
const topK = ref(5)
const searching = ref(false)
const result = ref<KbSearchResult | null>(null)

async function doSearch(): Promise<void> {
  if (!query.value.trim()) {
    ElMessage.warning('请输入检索问题')
    return
  }
  searching.value = true
  try {
    result.value = await kbApi.search(query.value.trim(), topK.value)
  } finally {
    searching.value = false
  }
}

const hitTag = computed(() => (h: KbSearchHit) => {
  if (h.score >= 0.6) return 'success'
  if (h.score >= 0.45) return 'warning'
  return 'info'
})
</script>

<template>
  <div class="sd-page kb-page">
    <div class="stat-row">
      <div class="stat-card">
        <div class="stat-label">文档</div>
        <div class="stat-value">{{ stats?.documents ?? 0 }}</div>
        <div class="stat-sub">已入库 {{ stats?.ready ?? 0 }} · 失败 {{ stats?.failed ?? 0 }}</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">片段</div>
        <div class="stat-value">{{ stats?.chunks ?? 0 }}</div>
        <div class="stat-sub">MySQL rag_chunk</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">向量</div>
        <div class="stat-value">{{ stats?.vectors ?? 0 }}</div>
        <div class="stat-sub">{{ stats?.collection ?? '—' }}</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">向量模型</div>
        <div class="stat-value small">{{ stats?.embedding ?? '—' }}</div>
        <div class="stat-sub">换模型需重建索引</div>
      </div>
    </div>

    <!-- 文档管理 -->
    <div class="sd-card panel">
        <div class="sd-toolbar">
          <el-input
            v-model="filters.keyword"
            placeholder="文档名关键字"
            clearable
            style="width: 200px"
            @keyup.enter="reset"
          />
          <el-select v-model="filters.status" placeholder="全部状态" clearable style="width: 130px">
            <el-option label="已入库" value="ready" />
            <el-option label="处理中" value="pending" />
            <el-option label="失败" value="failed" />
          </el-select>
          <el-button @click="reset">查询</el-button>
          <div class="spacer" />
          <el-button type="primary" @click="uploadVisible = true">上传文档</el-button>
        </div>

      <el-table v-loading="loading" :data="rows" stripe>
          <el-table-column prop="doc_name" label="文档" min-width="260" show-overflow-tooltip />
          <el-table-column prop="file_type" label="格式" width="70" />
          <el-table-column label="状态" width="90">
            <template #default="{ row }">
              <el-tag :type="STATUS[row.status]?.type ?? 'info'" size="small">
                {{ STATUS[row.status]?.label ?? row.status }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="片段" width="70">
            <template #default="{ row }">{{ row.chunk_count }}</template>
          </el-table-column>
          <el-table-column label="分块参数" width="110">
            <template #default="{ row }">
              <span class="muted">
                {{ row.chunk_size ?? '—' }} / {{ row.chunk_overlap ?? '—' }}
              </span>
            </template>
          </el-table-column>
          <el-table-column prop="owner_name" label="上传人" width="90" />
          <el-table-column label="上传时间" width="140">
            <template #default="{ row }">{{ formatTime(row.create_at) }}</template>
          </el-table-column>
          <el-table-column label="操作" width="180">
            <template #default="{ row }">
              <el-button link type="primary" :disabled="row.chunk_count === 0" @click="openChunks(row)">
                分块
              </el-button>
              <el-button link type="primary" @click="openReindex(row)">重建</el-button>
              <el-button link type="danger" @click="remove(row)">删除</el-button>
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
          @size-change="load"
        />
      </div>
    </div>

    <!-- 检索测试 -->
    <div class="sd-card panel search-panel">
        <div class="panel-title">
          检索测试
          <span class="muted">验证「片段 / 来源 / 分数」，与回答质量解耦</span>
        </div>
        <div class="search-bar">
          <el-input
            v-model="query"
            placeholder="例如：打印机卡纸怎么处理"
            clearable
            @keyup.enter="doSearch"
          />
          <el-select v-model="topK" style="width: 112px">
            <el-option v-for="k in [3, 5, 8, 10]" :key="k" :label="`Top ${k}`" :value="k" />
          </el-select>
          <el-button type="primary" :loading="searching" @click="doSearch">检索</el-button>
        </div>

        <div v-if="result" class="result-head">
          <span class="muted">
            {{ result.hits.length }} 条结果 · {{ result.took_ms }}ms · {{ result.embedding }}
          </span>
        </div>

        <el-alert
          v-if="result && result.note"
          type="info"
          :closable="false"
          show-icon
          :title="result.note"
          class="tip"
        />

        <div v-loading="searching" class="hits">
          <div v-for="h in result?.hits ?? []" :key="h.chunk_id" class="hit">
            <div class="hit-head">
              <el-tag :type="hitTag(h)" size="small" effect="plain">
                {{ h.score.toFixed(4) }}
              </el-tag>
              <span class="hit-cite">{{ h.citation }}</span>
            </div>
            <div class="hit-body">{{ h.content }}</div>
          </div>
          <el-empty
            v-if="!searching && result && result.hits.length === 0"
            description="没有命中片段"
            :image-size="60"
          />
        <div v-if="!result" class="hint">
          <p>检索结果是「稠密向量 + 余弦相似度」的原样输出，不含大模型参与。</p>
          <p>分数只反映语义相近程度，不代表答案正确——阶段三的问答会在此之上做引用约束。</p>
        </div>
      </div>
    </div>

    <!-- 上传 -->
    <el-dialog v-model="uploadVisible" title="上传文档" width="460px">
      <el-alert
        type="info"
        :closable="false"
        show-icon
        title="支持 md / txt / pdf，≤20MB"
        description="上传后会立即按 500 字 / 100 字重叠分块并写入向量库，通常 1~3 秒完成。"
        class="tip"
      />
      <el-form label-width="70px">
        <el-alert
          v-if="duplicateDoc"
          type="error"
          :closable="false"
          show-icon
          :title="`文件已上传过：#${duplicateDoc.document_id}（${duplicateDoc.status}）。删除旧文档或改文件名后再上传。`"
          class="tip"
        />
        <el-form-item label="文件">
          <el-upload
            :auto-upload="false"
            :limit="1"
            :on-change="pickFile"
            :on-remove="() => (uploadFile = null)"
            accept=".md,.txt,.pdf"
          >
            <el-button>选择文件</el-button>
          </el-upload>
        </el-form-item>
        <el-form-item label="说明">
          <el-input
            v-model="uploadRemark"
            type="textarea"
            :rows="2"
            maxlength="300"
            placeholder="版本或适用范围，如：v1.2 适用全部园区"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="uploadVisible = false">取消</el-button>
        <el-button type="primary" :loading="uploading" @click="doUpload">上传并入库</el-button>
      </template>
    </el-dialog>

    <!-- 分块预览 -->
    <el-drawer v-model="chunkVisible" size="620px" :title="`分块预览 · ${chunkDoc?.doc_name ?? ''}`">
      <div class="panel-title">
        共 {{ chunkTotal }} 个片段
        <span class="muted">块长 {{ chunkParams.size }} / 重叠 {{ chunkParams.overlap }}</span>
      </div>
      <div v-loading="chunkLoading" class="chunk-list">
        <div v-for="c in chunkRows" :key="c.id" class="chunk">
          <div class="chunk-head">
            <span class="chunk-no">#{{ c.chunk_index }}</span>
            <span class="muted">
              {{ c.page_no ? `第 ${c.page_no} 页 · ` : '' }}字符 {{ c.char_start }}–{{ c.char_end }}
              · 约 {{ c.token_count }} token
            </span>
          </div>
          <div class="chunk-body">{{ c.content }}</div>
        </div>
      </div>
      <div class="sd-pager">
        <el-pagination
          v-model:current-page="chunkPage"
          :page-size="10"
          :total="chunkTotal"
          layout="prev, pager, next"
          @current-change="loadChunks"
        />
      </div>
    </el-drawer>

    <!-- 重建索引 -->
    <el-dialog v-model="reindexVisible" title="重建索引" width="440px">
      <el-alert
        type="warning"
        :closable="false"
        show-icon
        title="重建会先删除该文档的旧片段与旧向量"
        description="用于对比不同分块参数的效果。重建期间该文档暂时检索不到。"
        class="tip"
      />
      <el-form label-width="90px">
        <el-form-item label="块长">
          <el-input-number v-model="reindexForm.chunk_size" :min="100" :max="2000" :step="50" />
        </el-form-item>
        <el-form-item label="重叠">
          <el-input-number v-model="reindexForm.chunk_overlap" :min="0" :max="500" :step="20" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="reindexVisible = false">取消</el-button>
        <el-button type="primary" :loading="reindexing" @click="doReindex">确认重建</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.stat-row {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--sd-gap);
  margin-bottom: var(--sd-gap);
}

.stat-card {
  background: var(--sd-panel);
  border: 1px solid var(--sd-border);
  border-radius: var(--sd-radius-lg);
  padding: 14px 16px;
  box-shadow: var(--sd-shadow);
}

.stat-label {
  font-size: 12px;
  color: var(--sd-text-sub);
}

.stat-value {
  font-size: 26px;
  font-weight: 600;
  margin: 4px 0 2px;
}

.stat-value.small {
  font-size: 15px;
  line-height: 34px;
}

.stat-sub {
  font-size: 12px;
  color: var(--sd-text-sub);
}

.search-panel {
  margin-top: var(--sd-gap);
}

.panel {
  padding: 14px 16px;
}

.panel-title {
  font-size: 14px;
  font-weight: 600;
  margin-bottom: 10px;
  display: flex;
  gap: 8px;
  align-items: baseline;
}

.spacer {
  flex: 1;
}

.muted {
  color: var(--sd-text-sub);
  font-size: 12px;
  font-weight: 400;
}

.tip {
  margin-bottom: 12px;
}

.search-bar {
  display: flex;
  gap: 8px;
  margin-bottom: 10px;
}

.result-head {
  margin-bottom: 6px;
}

.hits {
  min-height: 120px;
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}

/* 单条结果要占满两列（空状态/提示文案不能被网格劈成两半） */
.hits > .el-empty,
.hits > .hint {
  grid-column: 1 / -1;
}

.hit {
  border: 1px solid var(--sd-border);
  border-radius: var(--sd-radius);
  padding: 10px 12px;
  background: var(--sd-panel);
}

.hit-head {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 6px;
}

.hit-cite {
  font-size: 12px;
  color: var(--sd-text-sub);
}

.hit-body {
  font-size: 13px;
  line-height: 1.75;
  white-space: pre-wrap;
  max-height: 190px;
  overflow: auto;
}

.hint {
  font-size: 12px;
  color: var(--sd-text-sub);
  line-height: 1.8;
}

.chunk-list {
  max-height: calc(100vh - 220px);
  overflow: auto;
}

.chunk {
  border: 1px solid var(--sd-border);
  border-radius: var(--sd-radius);
  padding: 10px 12px;
  margin-bottom: 10px;
}

.chunk-head {
  display: flex;
  align-items: baseline;
  gap: 8px;
  margin-bottom: 6px;
}

.chunk-no {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 12px;
  color: var(--sd-primary);
}

.chunk-body {
  font-size: 13px;
  line-height: 1.75;
  white-space: pre-wrap;
}

.sd-pager {
  margin-top: 10px;
  display: flex;
  justify-content: flex-end;
}
</style>

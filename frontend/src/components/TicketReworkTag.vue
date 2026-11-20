<script setup lang="ts">
/**
 * 工单「返工」标记：同一件事，活动态和历史态必须长得不一样。
 *
 * is_returned / is_redirected 都是**一次性打上、闭环后不清零**的字段
 * （见 models/ticket.py 注释；事件流里可查是谁在什么时候退回的）。
 * 也就是说它们表达的是「曾发生过」，不是「现在待办」。所以：
 * - 单子还没闭环 → 深红「退回重做/错分退回」，这是给处理人的行动指令；
 * - 单子已闭环  → 灰「曾返工/曾错分」，只作历史事实，不和状态列的"已关闭"打架。
 *
 * 之前三处页面各写一套（分派台黄、专家台与验收台深红），
 * 且闭环单上照样亮红标，看着像"已关闭却还要重做"。这里统一口径。
 */
import { computed } from 'vue'

const props = withDefaults(
  defineProps<{
    /** 标记是否置位（1 = 曾发生） */
    flag?: number
    /** 当前工单状态：closed 时降级为历史态 */
    status?: string
    /** 退回来源：验收退回 / 错分退回 */
    kind?: 'returned' | 'redirected'
  }>(),
  { flag: 0, status: '', kind: 'returned' },
)

const TEXT = {
  returned: {
    active: '退回重做',
    history: '曾返工',
    tipActive: '报单人验收反馈未解决，已退回原处理人按反馈重做',
    tipHistory: '曾被报单人验收判无效退回，返工后已重新验收关闭',
  },
  redirected: {
    active: '错分退回',
    history: '曾错分',
    tipActive: '二线判为错分并退回，请改派到正确的专业组',
    tipHistory: '曾被二线判错分退回，改派后已闭环',
  },
}

const closed = computed(() => props.status === 'closed')
const text = computed(() => TEXT[props.kind])
const tip = computed(() => (closed.value ? text.value.tipHistory : text.value.tipActive))
</script>

<template>
  <el-tooltip v-if="flag === 1" :content="tip" placement="top">
    <!-- 已闭环：灰色描边，读作"过去返工过"，不抢占状态列的语义 -->
    <el-tag v-if="closed" type="info" size="small" effect="plain" class="rework-tag">
      {{ text.history }}
    </el-tag>
    <!-- 未闭环：深红实心，读作"这张要按反馈重做"，和普通新单区分开 -->
    <el-tag v-else type="danger" size="small" effect="dark" class="rework-tag">
      {{ text.active }}
    </el-tag>
  </el-tooltip>
</template>

<style scoped>
.rework-tag {
  margin-right: 6px;
}
</style>

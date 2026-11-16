import { ref, type Ref } from 'vue'

import type { PageResult } from '@/api/types'

/**
 * 列表分页复用：只管 page/pageSize/total/loading 与一次取数，
 * 筛选条件由页面自己的 reactive 对象持有，reset 时页面先重置条件再调 load()。
 */
export function usePagination<T>(
  fetcher: (page: number, pageSize: number) => Promise<PageResult<T>>,
  initialSize = 20,
) {
  const page = ref(1)
  const pageSize = ref(initialSize)
  const total = ref(0)
  const rows = ref([]) as Ref<T[]>
  const loading = ref(false)

  async function load(): Promise<void> {
    loading.value = true
    try {
      const result = await fetcher(page.value, pageSize.value)
      // 在末页删掉/处理掉最后一条时，页码不变会拿到空页：表格显示"暂无数据"
      // 但分页器还停在那页，用户以为数据丢了。这里统一回退一页重载，
      // 省得每个列表页的删除/回填/采纳回调都要记得调 reset()。
      if (result.items.length === 0 && page.value > 1 && result.total > 0) {
        page.value -= 1
        const prev = await fetcher(page.value, pageSize.value)
        rows.value = prev.items
        total.value = prev.total
      } else {
        rows.value = result.items
        total.value = result.total
      }
    } finally {
      loading.value = false
    }
  }

  function reset(): Promise<void> {
    page.value = 1
    return load()
  }

  return { page, pageSize, total, rows, loading, load, reset }
}

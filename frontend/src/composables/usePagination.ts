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
      rows.value = result.items
      total.value = result.total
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

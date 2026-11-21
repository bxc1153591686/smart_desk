import { onUnmounted } from 'vue'

import { onTicketChanged } from '@/utils/ticketSync'

/**
 * 列表页接入跨标签工单变更：别的登录位改了工单，本页自动重新取数。
 * 写操作所在的那个标签不会收到 storage 事件，它本来就已在自己的回调里 reload。
 */
export function useTicketSync(refresh: () => void | Promise<void>): void {
  const off = onTicketChanged(() => {
    void refresh()
  })
  onUnmounted(off)
}

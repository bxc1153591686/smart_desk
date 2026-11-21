/**
 * 跨标签页的工单变更广播。
 *
 * 多登录位用不同 token key 做了隔离，所以 auth.ts 的 storage 监听只同步"同一登录位"的 token；
 * 但"某张工单被分派/退回/闭环了"是整库事实，所有登录位的队列都该跟着变。
 * localStorage 是同源共享的，用一个独立的广播 key 就能把变更通知到其它标签，
 * 又不碰任何 token——不同账号依旧互不串号。
 */

const TICKET_CHANGE_KEY = 'smartdesk:ticket_change'

/** 写操作成功后调用：每次写唯一值，确保 storage 事件一定触发 */
export function notifyTicketChanged(): void {
  if (typeof window === 'undefined') return
  localStorage.setItem(TICKET_CHANGE_KEY, `${Date.now()}-${Math.random().toString(36).slice(2)}`)
}

/** 订阅其它标签的工单变更；返回取消订阅函数，组件卸载时调用 */
export function onTicketChanged(handler: () => void): () => void {
  if (typeof window === 'undefined') return () => {}
  const listener = (event: StorageEvent): void => {
    if (event.key !== TICKET_CHANGE_KEY || !event.newValue) return
    handler()
  }
  window.addEventListener('storage', listener)
  return () => window.removeEventListener('storage', listener)
}

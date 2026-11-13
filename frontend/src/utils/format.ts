/** 展示格式统一在这里，避免各页面自己拼字符串导致有的带秒有的不带。 */

export function formatTime(value: string | null | undefined): string {
  if (!value) return '—'
  // 后端返回的是本地时间（无时区后缀），直接按字符串截断比 new Date 再格式化更稳：
  // new Date('2026-11-13T18:33:15') 在部分浏览器按 UTC 解析，会显示成 10:33
  return value.replace('T', ' ').slice(0, 16)
}

/**
 * 极简 Markdown 渲染（只覆盖模型实际会输出的几种结构）。
 *
 * 为什么不上 markdown-it：阶段一没有表格/图片/嵌套列表的需求，而多一个运行时依赖
 * 就多一份"内网装不全"的风险。这里先转义再替换标记，顺序不能反——否则模型输出里的
 * `<script>` 会被当成 HTML。
 */

const ESCAPE_MAP: Record<string, string> = {
  '&': '&amp;',
  '<': '&lt;',
  '>': '&gt;',
  '"': '&quot;',
  "'": '&#39;',
}

function escapeHtml(text: string): string {
  return text.replace(/[&<>"']/g, (ch) => ESCAPE_MAP[ch] ?? ch)
}

function inline(text: string): string {
  return text
    .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
    .replace(/`([^`]+)`/g, '<code>$1</code>')
    // 引用编号给个上标样式：正文里 [1] 不显眼的话，用户找不到"这句话的依据在哪"
    .replace(/\[(\d{1,2})\]/g, '<sup class="cite-no">[$1]</sup>')
}

export function renderMarkdown(text: string | null | undefined): string {
  if (!text) return ''
  const lines = escapeHtml(text).split(/\r?\n/)
  const out: string[] = []
  let list: 'ol' | 'ul' | null = null

  const closeList = (): void => {
    if (list) {
      out.push(`</${list}>`)
      list = null
    }
  }

  for (const raw of lines) {
    const line = raw.trimEnd()
    if (!line.trim()) {
      closeList()
      continue
    }

    const ordered = line.match(/^\s*(\d+)[.)]\s+(.*)$/)
    const unordered = line.match(/^\s*[-*]\s+(.*)$/)
    const heading = line.match(/^#{1,6}\s+(.*)$/)

    if (ordered) {
      if (list !== 'ol') {
        closeList()
        out.push('<ol>')
        list = 'ol'
      }
      out.push(`<li>${inline(ordered[2])}</li>`)
    } else if (unordered) {
      if (list !== 'ul') {
        closeList()
        out.push('<ul>')
        list = 'ul'
      }
      out.push(`<li>${inline(unordered[1])}</li>`)
    } else if (heading) {
      closeList()
      out.push(`<p class="md-h">${inline(heading[1])}</p>`)
    } else {
      closeList()
      out.push(`<p>${inline(line)}</p>`)
    }
  }
  closeList()
  return out.join('')
}

/** 用户输入按纯文本展示，只保留换行 */
export function renderPlain(text: string | null | undefined): string {
  return escapeHtml(text ?? '').replace(/\r?\n/g, '<br/>')
}

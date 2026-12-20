export const methodTitle = 'Astra · 加密复盘 v1'
export const sources = ['当场记录', '赛后回忆', '题解回推', '同伴提示或转述', 'AI 辅助']
export const fields = [
  ['first', '第一反应', '以前见过类似题吗？最先试了什么？'],
  ['block', '卡点与尝试', '什么时候卡住的？失败的尝试告诉了你什么？'],
  ['idea', '做法与转折', '哪条线索让你改变方向？如果接受了提示，请记录时间和内容。'],
  ['check', '验证与结果', '怎么验证的？哪些条件不能去掉？还有什么没想明白？'],
  ['reflection', '感受与理解', '最意外的地方是什么？下次遇到什么信号，会想起这次经历？']
]
const prefix = 'astra-method-v1:'
const bytes = text => Uint8Array.from(atob(text), c => c.charCodeAt(0))
const encoder = new TextEncoder()
function key(secret) {
  return crypto.subtle.importKey('raw', bytes(secret), 'AES-GCM', false, ['encrypt', 'decrypt'])
}
function params(iv, login, prefix) {
  return { name: 'AES-GCM', iv, additionalData: encoder.encode(prefix + login.toLowerCase()) }
}
export async function sealEntry(secret, login, entry, prefix) {
  const iv = crypto.getRandomValues(new Uint8Array(12))
  const body = encoder.encode(JSON.stringify(entry))
  const cipher = await crypto.subtle.encrypt(params(iv, login, prefix), await key(secret), body)
  return prefix + btoa(String.fromCharCode(...iv, ...new Uint8Array(cipher)))
}

export function sealMethod(secret, login, entry) {
  return sealEntry(secret, login, entry, prefix)
}
export function readMethods(secret, items, problems) {
  return readEntries(secret, items, problems, methodTitle, prefix, entry =>
    sources.includes(entry.source) &&
    fields.every(([k]) => typeof entry[k] === 'string' && entry[k].length <= 2000) &&
    entry.reflection.trim())
}
export async function readEntries(secret, items, problems, title, prefix, valid) {
  const shared = await key(secret)
  const ids = new Set(problems.map(p => String(p.id)))
  const results = []
  const seen = new Set()
  for (const item of items) {
    if (item.title !== title || item.state !== 'open' || item.pull_request || item.user?.type !== 'User') continue
    const text = item.body?.trim()
    if (!text?.startsWith(prefix) || text.length > 60000 || seen.has(text)) continue
    try {
      const raw = bytes(text.slice(prefix.length))
      const plain = await crypto.subtle.decrypt(params(raw.slice(0, 12), item.user.login, prefix), shared, raw.slice(12))
      const entry = JSON.parse(new TextDecoder().decode(plain))
      if (!ids.has(entry.id) || !valid(entry)) continue
      seen.add(text)
      results.push({ entry, author: item.user.login, authorId: item.user.id, number: item.number, date: item.created_at })
    } catch { /* Ignore unrelated, malformed or unauthenticated public issues. */ }
  }
  return results
}

export function candidates(posts) {
  return posts.filter(({ entry }) => entry.consent === true).map(({ entry, number }) => ({
    issue: number, problem: entry.id, source: entry.source, status: '自述，待人类复核',
    notes: Object.fromEntries(fields.map(([k, label]) => [label, entry[k]]))
  }))
}

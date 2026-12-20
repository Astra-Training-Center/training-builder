import { readEntries, sealEntry } from './methods.js'

// Reviews live in this repository so an `issues` event can rebuild the site.
const repo = 'Astra-Training-Center/training-builder'
export const issues = `https://github.com/${repo}/issues`

const title = 'Astra · 加密评价 v1'
const prefix = 'astra-review-v1:'
export async function reviewUrl(secret, login, id, difficulty, quality, whyDifficulty, whyQuality) {
  const body = await sealEntry(secret, login, {
    id: String(id), difficulty, quality, reasons: [whyDifficulty.trim(), whyQuality.trim()]
  }, prefix)
  return `${issues}/new?${new URLSearchParams({ title, body })}`
}

export async function collectReviews(secret, items, problems) {
  const entries = await readEntries(secret, items, problems, title, prefix, entry =>
    [entry.difficulty, entry.quality].every(n => Number.isInteger(n) && n >= 1 && n <= 10) &&
    Array.isArray(entry.reasons) && entry.reasons.length === 2 &&
    entry.reasons.every(s => typeof s === 'string' && s.trim() && s.length <= 300))
  const latest = new Map()
  for (const { entry, authorId, author, number, date } of entries) {
    const key = `${entry.id}:${authorId}`
    if (latest.get(key)?.number > number) continue
    latest.set(key, { ...entry, author, number, date })
  }
  return [...latest.values()].sort((a, b) => b.number - a.number)
}

export function averages(posts) {
  if (!posts.length) return '暂无评分'
  const mean = key => (posts.reduce((sum, post) => sum + post[key], 0) / posts.length).toFixed(1)
  return `难度 ${mean('difficulty')} · 质量 ${mean('quality')} · ${posts.length} 人`
}

export async function fetchIssues(signal, headers = {}) {
  const items = []
  for (let page = 1; ; page++) {
    const response = await fetch(`https://api.github.com/repos/${repo}/issues?state=open&per_page=100&page=${page}`, {
      headers, referrerPolicy: 'no-referrer', cache: 'no-store', signal: AbortSignal.any([signal, AbortSignal.timeout(15000)])
    })
    if (!response.ok) throw new Error(`GitHub ${response.status}`)
    items.push(...await response.json())
    if (!response.headers.get('link')?.includes('rel="next"')) break
  }
  return items
}

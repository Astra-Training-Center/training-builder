const repo = 'Astra-Training-Center/astra-training-center.github.io'
export const issues = `https://github.com/${repo}/issues`

export function reviewUrl(id, difficulty, quality, whyDifficulty, whyQuality) {
  const title = `题目评价 · P${id}`
  const body = `## 难度 ${difficulty}/10\n${whyDifficulty.trim()}\n\n## 质量 ${quality}/10\n${whyQuality.trim()}`
  return `${issues}/new?${new URLSearchParams({ title, body })}`
}

export function collectReviews(items, problems) {
  const known = new Set(problems.map(p => String(p.id)))
  const latest = new Map()
  for (const item of items) {
    if (item.pull_request || item.state !== 'open' || item.user?.type !== 'User') continue
    const id = /^题目评价 · P([1-9]\d*)$/.exec(item.title)?.[1]
    if (!known.has(id)) continue
    const match = /^## 难度 (10|[1-9])\/10\n([\s\S]+?)\n## 质量 (10|[1-9])\/10\n([\s\S]+)$/.exec(
      item.body?.replaceAll('\r\n', '\n').trim() || ''
    )
    if (!match) continue
    const [, difficulty, first, quality, second] = match
    const reasons = [first.trim(), second.trim()]
    if (reasons.some(text => !text || text.length > 300 || /^## 质量 /m.test(text))) continue
    const key = `${id}:${item.user.id}`
    if (latest.get(key)?.number > item.number) continue
    latest.set(key, {
      id, difficulty: Number(difficulty), quality: Number(quality), reasons,
      author: item.user.login, number: item.number, date: item.created_at
    })
  }
  return [...latest.values()].sort((a, b) => b.number - a.number)
}

export function averages(posts) {
  if (!posts.length) return '暂无评分'
  const mean = key => (posts.reduce((sum, post) => sum + post[key], 0) / posts.length).toFixed(1)
  return `难度 ${mean('difficulty')} · 质量 ${mean('quality')} · ${posts.length} 人`
}

export async function fetchReviews(problems, headers = {}) {
  const items = []
  for (let page = 1; ; page++) {
    const response = await fetch(`https://api.github.com/repos/${repo}/issues?state=open&per_page=100&page=${page}`, {
      headers, referrerPolicy: 'no-referrer', cache: 'no-cache', signal: AbortSignal.timeout(15000)
    })
    if (!response.ok) throw new Error(`GitHub ${response.status}`)
    items.push(...await response.json())
    if (!response.headers.get('link')?.includes('rel="next"')) break
  }
  return collectReviews(items, problems)
}

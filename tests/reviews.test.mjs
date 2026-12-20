import test from 'node:test'
import assert from 'node:assert/strict'
import { averages, collectReviews, reviewUrl } from '../site-src/reviews.js'
import { candidates, fields, methodTitle, readMethods, sealMethod } from '../site-src/methods.js'

test('admin reflections round trip, respect source and consent, and stay separate from scores', async () => {
  const secret = btoa(String.fromCharCode(...crypto.getRandomValues(new Uint8Array(32))))
  const entry = {
    ...Object.fromEntries(fields.map(([k]) => [k, ''])),
    id: '1', source: '当场记录', reflection: '有点难\n我还没做完', consent: false
  }
  const body = await sealMethod(secret, 'Alice', entry)
  const item = { number: 6, state: 'open', title: methodTitle, body, user: { type: 'User', login: 'alice' } }
  const items = [item, { ...item, user: { type: 'User', login: 'other' } }, { ...item, state: 'closed' }]
  const posts = await readMethods(secret, items, problems)
  assert.deepEqual(posts.map(p => p.entry), [entry])
  assert.deepEqual(await collectReviews(secret, items, problems), [])
  assert.deepEqual(candidates(posts), [])
  entry.consent = true
  item.body = await sealMethod(secret, 'Alice', entry)
  const exported = candidates(await readMethods(secret, [item], problems))
  assert.equal(exported[0].notes['感受与理解'], entry.reflection)
  assert.equal(exported[0].author, undefined)
})

const problems = [{ id: 1 }, { id: 2 }]
const secret = btoa(String.fromCharCode(...crypto.getRandomValues(new Uint8Array(32))))
async function issue(number, author, id, difficulty, quality, reason = '清晰 & 简洁') {
  const url = new URL(await reviewUrl(secret, `user${author}`, id, difficulty, quality, '需要观察\n再推导', reason))
  assert.equal(decodeURIComponent(url.href).includes('需要观察'), false)
  return {
    ...Object.fromEntries(url.searchParams), number, state: 'open',
    user: { id: author, type: 'User', login: `user${author}` }
  }
}

test('preserve multiline reasons and average the latest open post per author per problem', async () => {
  const posts = await collectReviews(secret, [
    await issue(4, 1, 1, 10, 1), await issue(1, 1, 1, 5, 5), await issue(2, 2, 1, 9, 7),
    await issue(3, 1, 2, 2, 8), { ...await issue(5, 1, 1, 6, 6), state: 'closed' }
  ], problems)
  assert.deepEqual(posts.map(post => post.number), [4, 3, 2])
  assert.equal(averages(posts.filter(post => post.id === '1')), '难度 9.5 · 质量 4.0 · 2 人')
  assert.deepEqual(posts[0].reasons, ['需要观察\n再推导', '清晰 & 简洁'])
  assert.equal(averages([]), '暂无评分')
})

test('ignore plaintext, invalid scores, malformed or unrelated issues, and pull requests', async () => {
  const valid = await issue(1, 1, 1, 3, 4)
  assert.deepEqual(await collectReviews(secret, [
    await issue(2, 1, 3, 1, 1), await issue(3, 1, 1, 0, 1), await issue(4, 1, 1, 1, 11),
    { ...valid, body: null }, { ...valid, title: 'other' }, { ...valid, pull_request: {} },
    { ...valid, title: '题目评价 · P1', body: '## 难度 1/10\n测试\n\n## 质量 1/10\n测试' },
    { ...valid, user: { type: 'User', login: 'other' } },
    await issue(5, 1, 1, 1, 1, '  '), await issue(6, 1, 1, 1, 1, '长'.repeat(301))
  ], problems), [])
})

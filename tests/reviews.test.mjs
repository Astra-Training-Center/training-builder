import test from 'node:test'
import assert from 'node:assert/strict'
import { averages, collectReviews, reviewUrl } from '../site-src/reviews.js'

const problems = [{ id: 1 }, { id: 2 }]
function issue(number, author, id, difficulty, quality) {
  const url = new URL(reviewUrl(id, difficulty, quality, '需要观察\n再推导', '清晰 & 简洁'))
  return {
    ...Object.fromEntries(url.searchParams), number, state: 'open',
    user: { id: author, type: 'User', login: `user${author}` }
  }
}

test('preserve multiline reasons and average the latest open post per author per problem', () => {
  const posts = collectReviews([
    issue(4, 1, 1, 10, 1), issue(1, 1, 1, 5, 5), issue(2, 2, 1, 9, 7),
    issue(3, 1, 2, 2, 8), { ...issue(5, 1, 1, 6, 6), state: 'closed' }
  ], problems)
  assert.deepEqual(posts.map(post => post.number), [4, 3, 2])
  assert.equal(averages(posts.filter(post => post.id === '1')), '难度 9.5 · 质量 4.0 · 2 人')
  assert.deepEqual(posts[0].reasons, ['需要观察\n再推导', '清晰 & 简洁'])
  assert.equal(averages([]), '暂无评分')
})

test('ignore invalid scores, malformed or unrelated issues, and pull requests', () => {
  const valid = issue(1, 1, 1, 3, 4)
  assert.deepEqual(collectReviews([
    issue(2, 1, 3, 1, 1), issue(3, 1, 1, 0, 1), issue(4, 1, 1, 1, 11),
    { ...valid, body: null }, { ...valid, title: 'other' }, { ...valid, pull_request: {} },
    { ...valid, body: valid.body.replace('清晰 & 简洁', '  ') },
    { ...valid, body: valid.body + '长'.repeat(301) }
  ], problems), [])
})

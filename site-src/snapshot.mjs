import { readFile, writeFile } from 'node:fs/promises'
import { averages, fetchReviews } from './reviews.js'

const { problems } = JSON.parse(await readFile('dist/data/index.json', 'utf8'))
const posts = await fetchReviews(problems, { Authorization: `Bearer ${process.env.GH_TOKEN}` })
const scores = {}
for (const { id } of problems) {
  scores[id] = averages(posts.filter(post => post.id === String(id)))
}
await writeFile('dist/data/scores.json', JSON.stringify(scores))

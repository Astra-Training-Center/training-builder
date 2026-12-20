import { writeFile } from 'node:fs/promises'
import { fetchIssues } from './reviews.js'
import { methodTitle } from './methods.js'

if (!process.env.GH_TOKEN || !process.argv[2]) throw Error('Missing token or snapshot output path')
const entries = await fetchIssues(new AbortController().signal, {
  Authorization: `Bearer ${process.env.GH_TOKEN}`,
  Accept: 'application/vnd.github+json'
})
const issues = entries
  .filter(item => !item.pull_request && ['Astra · 加密评价 v1', methodTitle].includes(item.title))
  .map(item => ({
    title: item.title, body: item.body, number: item.number, state: item.state,
    created_at: item.created_at, user: {
      id: item.user?.id, login: item.user?.login, type: item.user?.type
    }
  }))
await writeFile(process.argv[2], JSON.stringify({ fetched_at: new Date().toISOString(), issues }), { mode: 0o600 })

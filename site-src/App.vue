<script setup>
import { computed, ref, watch, nextTick } from 'vue'
import Icon from './Icon.vue'
import Reviews from './Reviews.vue'
import Methods from './Methods.vue'
import { averages, collectReviews, fetchIssues } from './reviews.js'
import { methodTitle } from './methods.js'
import mark from './astra.svg'
import { jsonAt, decryptEnvelope, decryptResource, safeMarkdown, textOf, downloadBytes, contestZip } from './resources.js'

const nav = [['home', '首页', '#/'], ['book', '题库', '#/problems'], ['trophy', '比赛', '#/contests'], ['reviews', '题目评价', '#/reviews'], ['methods', '题目做法', '#/methods']]
const types = { default: '传统题', interactive: '交互题', submit_answer: '提交答案题', communication: '通信题' }
const index = ref({ problems: [], contests: [] })
const loading = ref(true)
const failed = ref(false)
const dark = ref(false)
const admin = ref(null)
const sessions = ref({})
const route = ref(location.hash || '#/')
const parts = computed(() => route.value.slice(2).split('/'))
const page = computed(() => parts.value[0] || 'home')
const id = computed(() => parts.value[1])
const home = computed(() => page.value === 'home')
const section = computed(() => page.value.startsWith('problem') ? 'book' : page.value.startsWith('contest') ? 'trophy' : page.value)
const methods = ref(null)
const posts = ref(null)
const reviewBusy = ref(false)
const reviewError = ref(false)
const scores = ref({})
async function refreshReviews() {
  if (reviewBusy.value) return
  reviewBusy.value = true
  reviewError.value = false
  try {
    const items = await fetchIssues()
    posts.value = collectReviews(items, index.value.problems)
    methods.value = items.filter(item => item.title === methodTitle)
  }
  catch {
    reviewError.value = true
    if (!posts.value) {
      try { scores.value = await jsonAt('scores.json') }
      catch { scores.value = {} }
    }
  }
  finally { reviewBusy.value = false }
}
function rating(pid) {
  if (!posts.value && scores.value[pid]) return scores.value[pid] + '（构建时）'
  if (!posts.value) return reviewError.value ? '评分加载失败' : '评分加载中…'
  return averages(posts.value.filter(post => post.id === String(pid)))
}
const problem = computed(() => index.value.problems.find(p => String(p.id) === id.value))
const contest = computed(() => index.value.contests.find(c => String(c.id) === id.value))
const record = computed(() => admin.value?.problems[id.value])
const event = computed(() => admin.value?.contests[id.value])
const session = computed(() => sessions.value[id.value])
const canReadContest = cid => Boolean(admin.value?.contests[cid] || sessions.value[cid])
// Keep only contest credentials for this tab. A cached key must still open
// the current authenticated manifest before the UI shows an unlocked contest.
const cacheName = 'astra:contests:' + new URL('.', document.baseURI).pathname
const contestKeys = new Map()
function saveContestKeys() {
  try {
    if (contestKeys.size) sessionStorage.setItem(cacheName, JSON.stringify([...contestKeys]))
    else sessionStorage.removeItem(cacheName)
  } catch { /* Storage disabled: keep access in memory only. */ }
}
async function restoreContests() {
  let cached
  try { cached = new Map(JSON.parse(sessionStorage.getItem(cacheName))) }
  catch { return }
  if (!cached.size) return
  await Promise.all(index.value.contests.map(async c => {
    const cachedKey = cached.get(c.manifest)
    if (!cachedKey) return
    contestKeys.set(c.manifest, cachedKey)
    try {
      const { content } = await decryptEnvelope(c.manifest, { cachedKey })
      if (contestKeys.get(c.manifest) !== cachedKey) return
      if (String(content.contest_id) !== String(c.id)) throw Error('Contest mismatch')
      sessions.value[c.id] = content
    } catch { contestKeys.delete(c.manifest) }
  }))
  saveContestKeys()
}
const rows = computed(() => {
  if (!event.value) return session.value?.problems || []
  return event.value.problems.map(entry => {
    const p = admin.value.problems[entry.problem_id]
    return { ...entry, ...p.config, resources: p.resources }
  })
})

const query = ref('')
const expanded = ref(false)
const selectedTypes = ref([])
const selectedTags = ref([])
const filterCount = computed(() => selectedTypes.value.length + selectedTags.value.length)
const tagQuery = ref('')
const contestQuery = ref('')
const tagsOf = p => p.tags || admin.value?.problems[p.id]?.config.tags || []
const tags = computed(() => [...new Set(index.value.problems.flatMap(tagsOf))].sort())
const visibleTags = computed(() => tags.value.filter(t => t.toLowerCase().includes(tagQuery.value.trim().toLowerCase())))
const matches = (item, value) => ('#' + item.id + ' ' + item.title).toLowerCase().includes(value.trim().toLowerCase())
const recent = items => items.slice(-5).reverse()
const problems = computed(() => home.value ? recent(index.value.problems) : index.value.problems.filter(p =>
  matches(p, query.value) &&
  (!selectedTypes.value.length || selectedTypes.value.includes(p.type)) &&
  selectedTags.value.every(t => tagsOf(p).includes(t))))
const contests = computed(() => home.value ? recent(index.value.contests) :
  index.value.contests.filter(c => matches(c, contestQuery.value)).reverse())
const memory = kb => kb % 1024 ? kb + ' KB' : kb / 1024 + ' MB'
function reset() {
  query.value = tagQuery.value = ''
  selectedTypes.value = []
  selectedTags.value = []
}
function toggle(list, value) {
  const i = list.indexOf(value)
  if (i < 0) list.push(value)
  else list.splice(i, 1)
}
function filterTag(t) {
  if (page.value !== 'problems') reset()
  toggle(selectedTags.value, t)
  location.hash = '/problems'
}

const dialog = ref(null)
const password = ref('')
const contestPassword = ref('')
const busy = ref(false)
const loginError = ref('')
const destination = ref('')
const message = ref('')
let timer
function notify(text) {
  message.value = text
  clearTimeout(timer)
  timer = setTimeout(() => { message.value = '' }, 3600)
}
function askAdmin(target = '') {
  cancelLogin()
  destination.value = target
  password.value = loginError.value = ''
  dialog.value.showModal()
}
function selectContest(c) { location.hash = '/contest/' + c.id }
function selectProblem(p) {
  const target = '/problem/' + p.id
  if (admin.value) location.hash = target
  else askAdmin(target)
}
let attempt = 0
function cancelLogin() {
  attempt++
  contestPassword.value = ''
  password.value = loginError.value = ''
  busy.value = false
  dialog.value?.close()
}
async function login(asAdmin) {
  const input = asAdmin ? password.value : contestPassword.value
  if (!input || busy.value) return
  const token = ++attempt
  busy.value = true
  loginError.value = ''
  try {
    const pointer = asAdmin ? await jsonAt('admin-v2.json', { cache: 'no-store' }) : contest.value
    const { content, raw } = await decryptEnvelope(pointer.manifest, { password: input })
    if (token !== attempt) return
    if (asAdmin) {
      if (!content.methods_key) {
        loginError.value = '管理员资料尚未更新，请稍后再次点击登录。'
        return
      }
      admin.value = content
      cancelLogin()
      if (destination.value) location.hash = destination.value
      notify('管理员已登录')
    } else {
      if (String(content.contest_id) !== id.value) throw Error('Contest mismatch')
      sessions.value[id.value] = content
      contestKeys.set(pointer.manifest, btoa(String.fromCharCode(...raw)))
      saveContestKeys()
      contestPassword.value = ''
    }
  } catch {
    if (token === attempt) loginError.value = '密码错误或资料不可用，请检查后重试。'
  } finally {
    if (token === attempt) busy.value = false
  }
}
function lock(all) {
  if (all) {
    if (!index.value.public_tags) reset()
    admin.value = null
    sessions.value = {}
    contestKeys.clear()
    if (page.value === 'problem') location.hash = '/problems'
    notify('管理员资料已锁定')
  } else {
    delete sessions.value[id.value]
    contestKeys.delete(contest.value.manifest)
    notify('本场比赛已锁定')
  }
  saveContestKeys()
  cancelLogin()
  clearReader()
}

const selected = ref('')
const html = ref('')
const source = ref('')
const reading = ref(false)
let urls = []
let revision = 0
function clearReader() {
  revision++
  reading.value = false
  selected.value = html.value = source.value = ''
  urls.forEach(url => URL.revokeObjectURL(url))
  urls = []
}
async function read(name, resource, attachments = {}, markdown = true) {
  clearReader()
  const current = revision
  const links = []
  selected.value = name
  reading.value = true
  try {
    const bytes = await decryptResource(resource)
    if (current !== revision) return
    if (markdown) {
      const title = page.value === 'problem' && name === 'statement.md' ? problem.value.title
        : name === '完整题面' ? (event.value?.title || contest.value?.title) : null
      const rendered = await safeMarkdown(textOf(bytes), attachments, links, title)
      if (current === revision) {
        html.value = rendered
        urls = links
      }
    } else {
      source.value = /\.(cpp|cc|c|h|hpp|py|sh|js|txt|ya?ml|json|in|java|pas|rs)$/i.test(name)
        ? textOf(bytes) : '此文件不支持在线预览，请下载后查看。'
    }
  } catch {
    if (current === revision) source.value = '资料读取失败，请刷新后重试。'
  } finally {
    if (current === revision) reading.value = false
    else links.forEach(url => URL.revokeObjectURL(url))
  }
}
function openFile(name) {
  const p = record.value
  read(name, p.file_resources[name], p.file_resources, /\.md$/i.test(name))
}
function openContest(name) {
  const c = event.value?.resources || session.value
  if (name === '比赛说明') return read(name, c.contest_md, c.contest_attachments)
  if (name === '内部备注') return read(name, c.contest_readme)
  const assets = {}
  for (const [key, value] of Object.entries(c.contest_attachments || {})) assets['contest-assets/' + key] = value
  for (const p of rows.value) {
    for (const [key, value] of Object.entries(p.resources.attachments)) assets['problems/' + p.letter + '/' + key] = value
  }
  read(name, c.statement, assets)
}
const downloading = ref(false)
async function download(name, resource) {
  const auth = admin.value
  if (!auth || downloading.value) return
  downloading.value = true
  try {
    const bytes = resource ? await decryptResource(resource) : await contestZip(auth, id.value)
    if (auth === admin.value) downloadBytes(bytes, name)
  } catch { notify('下载失败，请检查文件后重试。') }
  finally { downloading.value = false }
}

function navigate() {
  cancelLogin()
  route.value = location.hash || '#/'
  window.scrollTo(0, 0)
  if (page.value === 'admin') {
    history.replaceState(null, '', '#/')
    route.value = '#/'
    if (!admin.value) nextTick(() => askAdmin())
  }
}
window.addEventListener('hashchange', navigate)
watch([route, admin, session, loading], () => {
  clearReader()
  if (loading.value || failed.value) return
  if ((['reviews', 'problem', 'contest'].includes(page.value) || (page.value === 'methods' && admin.value)) && !posts.value) refreshReviews()
  if (page.value === 'problem' && problem.value) {
    if (record.value) openFile('statement.md')
  }
  if (page.value === 'contest' && (event.value || session.value)) openContest('比赛说明')
})
async function load() {
  loading.value = true
  failed.value = false
  try {
    index.value = await jsonAt('index.json')
    await restoreContests()
  }
  catch { failed.value = true }
  finally { loading.value = false }
}
if (page.value === 'admin') navigate()
load()
</script>

<template>
  <div class="site" :class="{ dark }">
    <header>
      <div class="wrap bar">
        <a class="brand" href="#/"><img :src="mark" alt="">Astra</a>
        <nav>
          <a v-for="[icon, label, href] in nav" :key="href" :href="href"
            :aria-current="section === icon ? 'page' : null">
            <Icon :name="icon" />{{ label }}
          </a>
        </nav>
        <div class="actions">
          <button class="theme" :aria-label="dark ? '切换浅色模式' : '切换深色模式'" @click="dark = !dark">
            <Icon :name="dark ? 'sun' : 'moon'" :size="19" />
          </button>
          <button v-if="admin" @click="lock(true)"><Icon name="lock" :size="16" />锁定管理员</button>
          <button v-else @click="askAdmin()"><Icon name="shield" :size="17" />管理员登录</button>
        </div>
      </div>
    </header>
    <main class="wrap">
      <div v-if="loading" class="notice">加载中…</div>
      <div v-else-if="failed" class="notice">无法加载目录。<button @click="load">重试</button></div>
      <template v-else-if="home || page === 'problems' || page === 'contests'">
        <section v-if="home || page === 'problems'">
          <div class="title">
            <component :is="home ? 'h2' : 'h1'"><Icon name="book" :size="22" />{{ home ? '最新题目' : '题库' }}</component>
            <a class="more" v-if="home" href="#/problems">全部题目 <Icon name="right" :size="16" /></a>
            <span v-else>共 {{ problems.length }} 道题目</span>
          </div>
          <div v-if="!home" class="problem-filters" @keydown.esc="expanded = false">
            <div class="filters">
              <label class="search"><Icon name="search"/><input v-model="query" type="search" placeholder="搜索题号或题名" aria-label="搜索题号或题名"></label>
              <button aria-controls="choices" :aria-expanded="expanded" @click="expanded = !expanded">
                <Icon name="filter" :size="16"/>筛选
                <span v-if="filterCount" class="count">{{ filterCount }}</span>
                <Icon name="right" :size="15" class="chevron"/>
              </button>
              <button class="reset" @click="reset">重置</button>
            </div>
            <div v-show="expanded" id="choices" class="panel choices">
              <div role="group" aria-labelledby="types-label">
                <div class="group-label"><strong id="types-label">题目类型</strong><span>符合任一项</span></div>
                <div class="options">
                  <button v-for="(label, key) in types" :key="key" :aria-pressed="selectedTypes.includes(key)" @click="toggle(selectedTypes, key)">
                    <Icon v-if="selectedTypes.includes(key)" name="check" :size="14"/>{{ label }}
                  </button>
                </div>
              </div>
              <div role="group" aria-labelledby="tags-label">
                <div class="group-label"><strong id="tags-label">题目标签</strong><span>同时包含所有选中标签</span>
                  <input v-if="tags.length > 10" v-model="tagQuery" type="search" aria-label="查找标签" placeholder="查找标签">
                </div>
                <div class="options">
                  <button v-for="t in visibleTags" :key="t" :aria-pressed="selectedTags.includes(t)" @click="toggle(selectedTags, t)">
                    <Icon v-if="selectedTags.includes(t)" name="check" :size="14"/>{{ t }}
                  </button>
                  <span v-if="!visibleTags.length">{{ tags.length ? '没有匹配的标签' : '暂无标签' }}</span>
                </div>
              </div>
            </div>
            <div v-if="filterCount && !expanded" class="options summary">
              <button v-for="key in selectedTypes" :key="'type-' + key" @click="toggle(selectedTypes, key)" :aria-label="'移除类型 ' + types[key]">
                {{ types[key] }} <Icon name="close" :size="14"/>
              </button>
              <button v-for="t in selectedTags" :key="'tag-' + t" @click="toggle(selectedTags, t)" :aria-label="'移除标签 ' + t">
                {{ t }} <Icon name="close" :size="14"/>
              </button>
            </div>
          </div>
          <div class="panel">
            <div class="grid problems headings"><span>题号</span><span>题目名称</span><span>题目类型</span><span>时间限制</span><span>空间限制</span><span>标签</span></div>
            <div class="grid problems row" v-for="p in problems" :key="p.id" @click="selectProblem(p)">
              <span class="number">#{{ p.id }}</span>
              <div class="problem-name">
                <button class="link" @click.stop="selectProblem(p)">{{ p.title }} <Icon v-if="!admin" name="lock" :size="14"/></button>
                <div @click.stop><a :href="'#/reviews/' + p.id">查看评价</a> · <a :href="'#/methods/' + p.id">题目做法</a></div>
              </div>
              <span>{{ types[p.type] }}</span><span>{{ p.time_limit }} ms</span><span>{{ memory(p.memory_limit) }}</span>
              <div class="tags"><button v-for="t in tagsOf(p)" :key="t" @click.stop="filterTag(t)">{{ t }}</button></div>
            </div>
            <div v-if="!problems.length" class="notice">{{ index.problems.length ? '没有符合筛选条件的题目' : '暂无题目' }}</div>
          </div>
        </section>
        <section v-if="home || page === 'contests'">
          <div class="title">
            <component :is="home ? 'h2' : 'h1'"><Icon name="trophy" :size="22" />{{ home ? '近期比赛' : '比赛' }}</component>
            <a class="more" v-if="home" href="#/contests">全部比赛 <Icon name="right" :size="16" /></a>
            <span v-else>共 {{ contests.length }} 场比赛</span>
          </div>
          <div v-if="!home" class="filters">
            <label class="search"><Icon name="search"/><input v-model="contestQuery" type="search" placeholder="搜索比赛编号或名称" aria-label="搜索比赛编号或名称"></label>
          </div>
          <div class="panel">
            <div class="grid contests headings"><span>编号</span><span>比赛名称</span><span>题目数量</span><span>访问权限</span><span></span></div>
            <div class="grid contests row" v-for="c in contests" :key="c.id" @click="selectContest(c)">
              <span class="number">#{{ c.id }}</span>
              <a class="link" :href="'#/contest/' + c.id">{{ c.title }} <Icon v-if="!canReadContest(c.id)" name="lock" :size="14"/></a>
              <span>{{ c.problem_count }} 道题</span>
              <span class="access">{{ canReadContest(c.id) ? '已解锁' : '需要密码' }}</span>
              <a class="btn" :href="'#/contest/' + c.id">进入比赛 <Icon name="arrow" :size="15"/></a>
            </div>
            <div v-if="!contests.length" class="notice">{{ index.contests.length ? '没有匹配的比赛' : '暂无比赛' }}</div>
          </div>
        </section>
      </template>
      <template v-else-if="page === 'methods' && (!id || problem)">
        <Methods v-if="admin" :key="'methods-' + id"
          :problems="index.problems" :problem="problem" :items="methods" :secret="admin.methods_key"
          :busy="reviewBusy" :error="reviewError" @refresh="refreshReviews"/>
        <div v-else class="panel notice"><Icon name="lock"/>输入管理员密码后可阅读和撰写题目做法。
          <button @click="askAdmin()">管理员登录</button>
        </div>
      </template>
      <Reviews v-else-if="page === 'reviews' && (!id || problem)" :key="id || 'all'"
        :problems="index.problems" :problem="problem" :posts="posts"
        :busy="reviewBusy" :error="reviewError" :snapshot="scores[id]" @refresh="refreshReviews"/>
      <template v-else-if="page === 'problem' && problem">
        <a class="crumb" href="#/problems">题库 <Icon name="right" :size="14"/> #{{ id }}</a>
        <div class="title">
          <h1>{{ problem.title }}</h1>
          <button v-if="record" :disabled="downloading" @click="download(id + '.zip', record.admin_archive)"><Icon name="download"/>下载题目包</button>
        </div>
        <div class="meta">
          <span>{{ types[problem.type] }}</span><span>{{ problem.time_limit }} ms</span><span>{{ memory(problem.memory_limit) }}</span>
          <div class="tags"><button v-for="t in tagsOf(problem)" :key="t" @click="filterTag(t)">{{ t }}</button></div>
          <a :href="'#/reviews/' + id">{{ rating(id) }} · 题目评价</a>
          <a :href="'#/methods/' + id">题目做法</a>
        </div>
        <div class="panel notice" v-if="!record"><Icon name="lock"/>需要管理员密码才能查看题目。<button @click="askAdmin()">管理员登录</button></div>
        <div class="panel" v-else>
          <div class="tools">
            <button :class="{ active: selected === 'statement.md' }" @click="openFile('statement.md')">题面</button>
            <select :value="selected" aria-label="浏览题目文件" @change="openFile($event.target.value)">
              <option v-for="f in record.files" :key="f">{{ f }}</option>
            </select>
            <button class="file-download" aria-label="下载文件" :disabled="!selected || downloading" @click="download(selected.split('/').pop(), record.file_resources[selected])">
              <Icon name="download" :size="16"/><span>下载文件</span>
            </button>
          </div>
          <article v-if="html" v-html="html"></article>
          <pre v-else>{{ reading ? '加载中…' : source }}</pre>
        </div>
      </template>
      <template v-else-if="page === 'contest' && contest">
        <a class="crumb" href="#/contests">比赛 <Icon name="right" :size="14"/> #{{ id }}</a>
        <div class="title">
          <h1>{{ event?.title || contest.title }} <Icon v-if="!canReadContest(id)" name="lock" :size="19"/></h1>
          <button v-if="event" :disabled="downloading" @click="download('contest-' + id + '.zip')"><Icon name="download"/>下载比赛包</button>
          <button v-else-if="session" @click="lock(false)">锁定本场</button>
        </div>
        <form v-if="!session && !event" class="panel login" @submit.prevent="login(false)">
          <h2>输入比赛密码</h2>
          <p>本场共 {{ contest.problem_count }} 道题。解锁后可阅读比赛说明和题面。</p>
          <input type="password" required v-model="contestPassword" placeholder="比赛密码" aria-label="比赛密码" autocomplete="off">
          <div v-if="loginError" role="alert">{{ loginError }}</div>
          <button class="primary" :disabled="busy">{{ busy ? '验证中…' : '解锁比赛' }}</button>
        </form>
        <div v-else class="panel">
          <div class="tools">
            <button v-for="name in ['比赛说明', '完整题面']" :key="name" :class="{ active: selected === name }" @click="openContest(name)">{{ name }}</button>
            <button v-if="event?.resources.contest_readme" :class="{ active: selected === '内部备注' }" @click="openContest('内部备注')">内部备注</button>
            <button v-if="event?.files_resources?.['sol.md']" :disabled="downloading" @click="download('sol.md', event.files_resources['sol.md'])"><Icon name="download" :size="16"/>下载题解汇总</button>
            <button v-if="event" :disabled="downloading" @click="download('statement.md', event.resources.statement)"><Icon name="download" :size="16"/>下载题面</button>
          </div>
          <div class="tools paper" v-for="p in rows" :key="p.letter">
            <button class="link" @click="read(p.letter, p.resources.statement, p.resources.attachments)">{{ p.letter }}. {{ p.title }}</button>
            <span>{{ p.time_limit }} ms</span><span>{{ memory(p.memory_limit) }}</span>
            <span>{{ p.file_io ? p.file_io + '.in / ' + p.file_io + '.out' : '标准输入输出' }}</span>
            <a v-if="p.problem_id || p.id" :href="'#/reviews/' + (p.problem_id || p.id)">{{ rating(p.problem_id || p.id) }} · 评价</a>
            <a :href="'#/methods/' + p.problem_id">题目做法</a>
          </div>
          <article v-if="html" v-html="html"></article>
          <pre v-else>{{ reading ? '加载中…' : source }}</pre>
        </div>
      </template>
      <div v-else class="notice">未找到此页面。<a href="#/">返回首页</a></div>
    </main>
    <footer class="wrap"><img :src="mark" alt="">Astra Training Center</footer>
    <dialog ref="dialog" aria-labelledby="login-title" @cancel.prevent="cancelLogin" @click.self="cancelLogin">
      <form class="login" @submit.prevent="login(true)">
        <button class="dismiss" type="button" aria-label="关闭" @click="cancelLogin"><Icon name="close"/></button>
        <h2 id="login-title"><Icon name="shield" :size="22"/>管理员登录</h2>
        <p>{{ destination ? '查看题库中的完整题目需要管理员密码。' : '登录后可查看题面、题解和源文件。' }}</p>
        <input autofocus type="password" v-model="password" placeholder="管理员密码" aria-label="管理员密码" required autocomplete="off">
        <div v-if="loginError" role="alert">{{ loginError }}</div>
        <button class="primary" :disabled="busy">{{ busy ? '验证中…' : '登录' }}</button>
      </form>
    </dialog>
    <div class="toast" role="status" v-if="message">{{ message }}</div>
  </div>
</template>

import { createApp, computed, ref } from 'vue'
import { marked } from 'marked'
import DOMPurify from 'dompurify'
import { argon2id } from 'hash-wasm'
import JSZip from 'jszip'
import './styles.css'

const DATA = new URL('data/', document.baseURI)
const urlFor = (url) => new URL(String(url || '').replace(/^\/+/, ''), DATA).href
const b64 = (v) => Uint8Array.from(atob(v), (c) => c.charCodeAt(0))
async function jsonAt(source) {
  const url = typeof source === 'string' ? urlFor(source) : source
  const r = await fetch(url)
  if (!r.ok) throw Error(`HTTP ${r.status}`)
  return r.json()
}
async function passwordKey(password, kdf) {
  if (kdf?.name !== 'argon2id') throw Error('Unsupported KDF')
  const raw = await argon2id({ password, salt: b64(kdf.salt), memorySize: Number(kdf.memory_kib || 65536), iterations: Number(kdf.iterations || 3), parallelism: Number(kdf.parallelism || 1), hashLength: 32, outputType: 'binary' })
  return crypto.subtle.importKey('raw', raw, 'AES-GCM', false, ['decrypt'])
}
async function decryptEnvelope(source, password) {
  const env = await jsonAt(source)
  if (env.version !== 1 || env.cipher?.name !== 'aes-256-gcm') throw Error('Unsupported envelope')
  const key = await passwordKey(password, env.kdf)
  const plain = await crypto.subtle.decrypt({ name: 'AES-GCM', iv: b64(env.cipher.nonce), tagLength: 128 }, key, b64(env.cipher.ciphertext))
  return JSON.parse(new TextDecoder().decode(plain))
}
async function decryptResource(resource) {
  if (!resource?.key || !resource?.url) throw Error('Missing encrypted resource reference')
  const env = await jsonAt(resource.url)
  if (env.version !== 1 || env.cipher?.name !== 'aes-256-gcm') throw Error('Unsupported resource envelope')
  const key = await crypto.subtle.importKey('raw', b64(resource.key), 'AES-GCM', false, ['decrypt'])
  return new Uint8Array(await crypto.subtle.decrypt({ name: 'AES-GCM', iv: b64(env.cipher.nonce), tagLength: 128 }, key, b64(env.cipher.ciphertext)))
}
const md = (value) => DOMPurify.sanitize(marked.parse(value || '', { async: false }), { ALLOWED_TAGS: ['a','blockquote','br','code','del','em','h1','h2','h3','h4','h5','h6','hr','img','li','ol','p','pre','strong','sub','sup','table','tbody','td','th','thead','tr','ul'], ALLOWED_ATTR: ['href','src','alt','title','colspan','rowspan'], FORBID_ATTR: ['style'] })
const textOf = (bytes) => new TextDecoder().decode(bytes)
async function safeMarkdown(value, attachments = {}) {
  const clean = md(value)
  const parsed = new DOMParser().parseFromString(clean, 'text/html')
  const allowed = new Map(Object.entries(attachments))
  for (const image of [...parsed.querySelectorAll('img')]) {
    const src = image.getAttribute('src') || ''
    const pathname = src.split(/[?#]/, 1)[0]
    let ref = allowed.get(pathname)
    if (!ref) {
      try { ref = allowed.get(decodeURIComponent(pathname)) } catch { /* ignore malformed URL */ }
    }
    // Never let Markdown choose an arbitrary URL or encrypted path.
    if (!ref) { image.remove(); continue }
    try {
      const bytes = await decryptResource(ref)
      const ext = src.split('.').pop().toLowerCase()
      const mime = ({ png: 'image/png', jpg: 'image/jpeg', jpeg: 'image/jpeg', gif: 'image/gif', webp: 'image/webp', svg: 'image/svg+xml' })[ext] || 'application/octet-stream'
      image.src = URL.createObjectURL(new Blob([bytes], { type: mime }))
    } catch { image.remove() }
  }
  for (const link of [...parsed.querySelectorAll('a[href]')]) {
    const href = link.getAttribute('href') || ''
    if (/^(?:https?:|mailto:|#)/i.test(href)) continue
    const pathname = href.split(/[?#]/, 1)[0]
    let ref = allowed.get(pathname)
    if (!ref) {
      try { ref = allowed.get(decodeURIComponent(pathname)) } catch { /* ignore malformed URL */ }
    }
    // Relative attachments are only linked when included in the decrypted
    // manifest allowlist; never issue an unauthenticated plaintext request.
    if (!ref) { link.removeAttribute('href'); continue }
    try {
      const bytes = await decryptResource(ref)
      link.href = URL.createObjectURL(new Blob([bytes], { type: 'application/octet-stream' }))
      link.download = pathname.split('/').pop() || 'attachment'
    } catch { link.removeAttribute('href') }
  }
  return parsed.body.innerHTML
}
const downloadBytes = (bytes, name, type = 'application/octet-stream') => {
  const href = URL.createObjectURL(new Blob([bytes], { type })); const a = document.createElement('a'); a.href = href; a.download = name; a.click(); setTimeout(() => URL.revokeObjectURL(href), 1200)
}
const shortFile = (ref) => ref?.url ? String(ref.url).split('/').pop() : ''

const App = {
  setup() {
    const index = ref({ contests: [], problems: [], public_tags: false }); const loading = ref(true); const loadError = ref('')
    const route = ref(location.hash || '#/'); const selectedContest = ref(null); const pass = ref(''); const unlockBusy = ref(false); const unlockError = ref('')
    const contestSessions = ref({}); const adminPassword = ref(''); const adminBusy = ref(false); const adminError = ref(''); const adminContent = ref(null); const toast = ref('')
    const query = ref(''); const selectedTypes = ref([]); const selectedTags = ref([]); const adminReadme = ref(''); const contestReadme = ref('')
    const selectedAdminFile = ref(''); const adminFileHtml = ref(''); const adminFileText = ref(''); const adminFileKind = ref('')
    const routeParts = computed(() => route.value.replace(/^#\/?/, '').split('/').filter(Boolean))
    const routeName = computed(() => routeParts.value[0] || 'home')
    const routeContest = computed(() => index.value.contests.find((c) => String(c.id) === routeParts.value[1]) || null)
    const routeProblem = computed(() => index.value.problems.find((p) => String(p.id) === routeParts.value[1]) || null)
    const currentSession = computed(() => {
      if (!routeContest.value) return null
      const session = contestSessions.value[String(routeContest.value.id)]
      if (session && !isAdmin.value) return session
      const adminContest = adminContent.value?.contests?.[String(routeContest.value.id)]
      if (!adminContest) return null
      return { ...adminContest, statement: adminContest.resources?.statement, contest_md: adminContest.resources?.contest_md,
        problems: (adminContest.problems || []).map((entry) => {
          const p = adminContent.value?.problems?.[String(entry.problem_id)]
          return { ...p?.config, letter: entry.letter, problem_id: entry.problem_id, title: p?.config?.title,
            time_limit: p?.config?.time_limit, memory_limit: p?.config?.memory_limit, file_io: p?.config?.file_io,
            resources: p?.resources }
        }) }
    })
    const isAdmin = computed(() => !!adminContent.value)
    const typeOptions = computed(() => [...new Set(index.value.problems.map((p) => p.type).filter(Boolean))].sort())
    const tagOptions = computed(() => index.value.public_tags ? [...new Set(index.value.problems.flatMap((p) => p.tags || []))].sort() : (adminContent.value?.tag_list || []))
    const problemTags = (p) => p.tags || adminContent.value?.problems?.[String(p.id)]?.config?.tags || []
    const typeName = (type) => ({ default: '传统题', interactive: '交互题', submit_answer: '提交答案题', communication: '通信题' })[type] || type
    const visibleProblems = computed(() => {
      const q = query.value.trim().toLocaleLowerCase()
      return index.value.problems.filter((p) => (!q || String(p.id).includes(q) || p.title.toLocaleLowerCase().includes(q)) && (!selectedTypes.value.length || selectedTypes.value.includes(p.type)) && selectedTags.value.every((t) => problemTags(p).includes(t)))
    })
    const notify = (m) => { toast.value = m; setTimeout(() => { toast.value = '' }, 3200) }
    const navigate = (to) => { location.hash = to }
    const resetFilters = () => { query.value = ''; selectedTypes.value = []; selectedTags.value = [] }
    const toggleItem = (list, item) => { const i = list.indexOf(item); if (i >= 0) list.splice(i, 1); else list.push(item) }
    const openContest = (c) => { selectedContest.value = c; pass.value = ''; unlockError.value = ''; contestReadme.value = ''; navigate(`/contest/${c.id}`) }
    const lockContest = (id) => { const next = { ...contestSessions.value }; delete next[String(id)]; contestSessions.value = next; if (selectedContest.value?.id === id) { selectedContest.value = null; pass.value = ''; contestReadme.value = '' } }
    const unlockContest = async () => {
      if (!routeContest.value || !pass.value) return (unlockError.value = '请输入比赛密码')
      unlockBusy.value = true; unlockError.value = ''
      try { const manifest = await decryptEnvelope(routeContest.value.manifest, pass.value); contestSessions.value = { ...contestSessions.value, [String(routeContest.value.id)]: manifest }; selectedContest.value = routeContest.value; pass.value = '' }
      catch (e) { unlockError.value = '密码不正确，或加密文件不可用。'; console.warn(e) }
      finally { unlockBusy.value = false }
    }
    const unlockAdmin = async () => {
      if (!adminPassword.value) return (adminError.value = '请输入管理员密码')
      adminBusy.value = true; adminError.value = ''
      try {
        const pointer = await jsonAt('admin.json')
        adminContent.value = await decryptEnvelope(pointer.manifest, adminPassword.value)
        adminPassword.value = ''
      } catch (e) { adminError.value = '密码不正确，或管理员文件不可用。'; console.warn(e) }
      finally { adminBusy.value = false }
    }
    const lockAdmin = () => { adminContent.value = null; adminPassword.value = ''; adminReadme.value = ''; contestSessions.value = {}; notify('管理员资料已锁定') }
    const downloadRef = async (r, name) => { try { downloadBytes(await decryptResource(r), name || shortFile(r)) } catch (e) { notify('资料解密失败或文件暂不可用。'); console.warn(e) } }
    const downloadProblemArchive = (resource, id = routeProblem.value?.id) => downloadRef(resource, `${id}.zip`)
    const downloadContestArchive = (resource, id = routeContest.value?.id) => downloadRef(resource, `contest-${id}.zip`)
    const showContestStatement = async () => { try { const data = textOf(await decryptResource(currentSession.value.statement)); const assets = {}; for (const p of currentSession.value.problems || []) for (const [name, ref] of Object.entries(p.resources?.attachments || {})) assets[`problems/${p.letter}/${name}`] = ref; currentSession.value.statementHtml = await safeMarkdown(data, assets) } catch (e) { notify('比赛题面加载失败。'); console.warn(e) } }
    const showContestProblem = async (problem) => { try { const assets = Object.fromEntries(Object.entries(problem.resources?.attachments || {}).flatMap(([name, ref]) => [[name, ref], [`problems/${problem.letter}/${name}`, ref]])); problem.statementHtml = await safeMarkdown(textOf(await decryptResource(problem.resources.statement)), assets) } catch (e) { notify('题面加载失败。'); console.warn(e) } }
    const showContestIntro = async () => { try { currentSession.value.contestHtml = await safeMarkdown(textOf(await decryptResource(currentSession.value.contest_md)), currentSession.value.contest_attachments || {}) } catch (e) { notify('比赛说明加载失败。'); console.warn(e) } }
    const showProblemStatement = async () => { const p = adminContent.value?.problems?.[String(routeProblem.value?.id)]; if (!p) return; try { p.statementHtml = await safeMarkdown(textOf(await decryptResource(p.resources.statement)), p.resources.attachments || {}) } catch (e) { notify('题面加载失败。'); console.warn(e) } }
    const showContestReadme = async () => { const c = adminContent.value?.contests?.[String(routeContest.value?.id)]; if (!c?.resources?.contest_readme) return; try { contestReadme.value = await safeMarkdown(textOf(await decryptResource(c.resources.contest_readme))) } catch (e) { notify('内部说明加载失败。'); console.warn(e) } }
    const showAdminFile = async (name) => {
      const p = selectedAdminProblem.value; const resource = p?.file_resources?.[name]
      if (!resource) return notify('该文件没有可用的加密资源。')
      selectedAdminFile.value = name; adminFileHtml.value = ''; adminFileText.value = ''; adminFileKind.value = ''
      try {
        const bytes = await decryptResource(resource); const text = textOf(bytes); const ext = name.split('.').pop().toLowerCase()
        if (ext === 'md' || ext === 'markdown') { adminFileKind.value = 'markdown'; adminFileHtml.value = await safeMarkdown(text, p.file_resources || p.resources?.attachments || {}) }
        else if (/^(cpp|cc|cxx|c|h|hpp|sh|bash|yml|yaml|txt|py|json)$/i.test(ext)) { adminFileKind.value = 'code'; adminFileText.value = text }
        else { adminFileKind.value = 'other' }
      } catch (e) { selectedAdminFile.value = ''; notify('文件解密失败或内容不可用。'); console.warn(e) }
    }
    const downloadAdminFile = async (name) => { const resource = selectedAdminProblem.value?.file_resources?.[name]; if (resource) await downloadRef(resource, name.split('/').pop()) }
    const showAdminContestResource = async (field, htmlField, errorText) => {
      const c = selectedAdminContest.value; const resource = c?.resources?.[field]
      if (!resource) return notify('该比赛资源不可用。')
      try { c[htmlField] = await safeMarkdown(textOf(await decryptResource(resource))) }
      catch (e) { notify(errorText); console.warn(e) }
    }
    const showAdminContestStatement = async () => { const c = selectedAdminContest.value; const resource = c?.resources?.statement; if (!resource) return notify('比赛题面不可用。'); try { const attachments = {}; for (const [name, ref] of Object.entries(c.resources?.contest_attachments || {})) attachments[`contest-assets/${name}`] = ref; for (const entry of c.problems || []) { const p = adminContent.value?.problems?.[String(entry.problem_id)]; for (const [name, ref] of Object.entries(p?.resources?.attachments || {})) attachments[`problems/${entry.letter}/${name}`] = ref } c.statementHtml = await safeMarkdown(textOf(await decryptResource(resource)), attachments) } catch (e) { notify('比赛题面加载失败。'); console.warn(e) } }
    const showAdminContestMd = async () => { const c = selectedAdminContest.value; if (!c?.resources?.contest_md) return notify('比赛说明不可用。'); try { c.contestMdHtml = await safeMarkdown(textOf(await decryptResource(c.resources.contest_md)), c.resources.contest_attachments || {}) } catch (e) { notify('比赛说明加载失败。'); console.warn(e) } }
    const showAdminContestReadme = async () => { const c = selectedAdminContest.value; const resource = c?.files_resources?.['README.md'] || c?.resources?.contest_readme; if (!resource) return notify('比赛内部说明不可用。'); try { c.readmeHtml = await safeMarkdown(textOf(await decryptResource(resource))) } catch (e) { notify('内部说明加载失败。'); console.warn(e) } }
    const downloadAdminContestStatement = async () => { const resource = selectedAdminContest.value?.resources?.statement; if (resource) await downloadRef(resource, `contest-${routeContest.value.id}-statement.md`) }
    const downloadContestPackage = async (contestId) => {
      const c = adminContent.value?.contests?.[String(contestId)]
      if (!c) return notify('管理员比赛清单不可用。')
      try {
        const files = new Map(); const problemEntries = Array.isArray(c.problems) ? c.problems : (c.config?.problems || []).map((id, i) => ({ letter: String.fromCharCode(65 + i), problem_id: id }))
        const add = async (path, ref) => { if (ref) files.set(path, await decryptResource(ref)) }
        const rootName = `contest-${contestId}`
        for (const [name, ref] of Object.entries(c.files_resources || {})) await add(`${rootName}/${name}`, ref)
        // Fallbacks keep compatibility with admin manifest versions before the
        // explicit files_resources map; the builder is expected to provide it.
        await add(`${rootName}/statement.md`, c.resources?.admin_statement || c.resources?.statement)
        await add(`${rootName}/contest.md`, c.resources?.contest_md)
        for (const entry of problemEntries) {
          const lab = String(entry.letter); const pid = String(entry.problem_id ?? entry.id)
          const problem = adminContent.value?.problems?.[pid]
          if (!problem) throw Error(`Problem ${pid} missing from admin manifest`)
          for (const [rel, ref] of Object.entries(problem.file_resources || {})) await add(`${rootName}/problems/${lab}/${rel}`, ref)
        }
        const zip = new JSZip()
        for (const [path, bytes] of files) zip.file(path, bytes)
        const blob = await zip.generateAsync({ type: 'uint8array', compression: 'DEFLATE', compressionOptions: { level: 6 } })
        downloadBytes(blob, `contest-${contestId}.zip`, 'application/zip')
      } catch (e) { notify('比赛构建包组装失败。'); console.warn(e) }
    }
    const selectedAdminProblem = computed(() => adminContent.value?.problems?.[String(routeProblem.value?.id)] || null)
    const selectedAdminContest = computed(() => adminContent.value?.contests?.[String(routeContest.value?.id)] || null)
    const selectProblem = (p) => navigate(`/problem/${p.id}`)
    const toggleTheme = () => document.documentElement.classList.toggle('dark')
    addEventListener('hashchange', () => { route.value = location.hash || '#/' })
    fetch(urlFor('index.json')).then((r) => { if (!r.ok) throw Error(`HTTP ${r.status}`); return r.json() }).then((d) => { index.value = d; if (routeName.value === 'contest') selectedContest.value = routeContest.value }).catch((e) => { loadError.value = '资料目录暂时无法加载，请稍后刷新。'; console.warn(e) }).finally(() => { loading.value = false })
    return { index, loading, loadError, route, routeName, routeParts, routeContest, routeProblem, selectedContest, currentSession, selectedAdminProblem, selectedAdminContest, selectedAdminFile, adminFileHtml, adminFileText, adminFileKind, adminContent, isAdmin, pass, unlockBusy, unlockError, adminPassword, adminBusy, adminError, query, selectedTypes, selectedTags, typeOptions, typeName, tagOptions, problemTags, visibleProblems, toast, contestReadme, md, navigate, openContest, lockContest, unlockContest, unlockAdmin, lockAdmin, downloadRef, downloadProblemArchive, downloadContestArchive, downloadContestPackage, showContestStatement, showContestIntro, showContestProblem, showProblemStatement, showContestReadme, showAdminFile, downloadAdminFile, showAdminContestStatement, showAdminContestMd, showAdminContestReadme, downloadAdminContestStatement, selectProblem, resetFilters, toggleItem, toggleTheme, shortFile }
  },
  template: `<div class="app-shell"><header class="topbar"><a class="brand" href="#/" aria-label="训练营首页"><span class="brand-mark">T</span><span>训练营<span class="brand-dot">.</span></span></a><nav aria-label="主导航"><a href="#/" :class="{active:routeName==='home'}">题库</a><a href="#/admin" :class="{active:routeName==='admin'}">管理入口</a></nav><div class="header-actions"><span v-if="isAdmin" class="status-pill">管理员已解锁 <button @click="lockAdmin">锁定</button></span><button class="theme-toggle" aria-label="切换深色模式" @click="toggleTheme">◐</button><span v-if="!isAdmin" class="status-pill"><span class="status-dot"></span>加密资料</span></div></header><main>
  <section v-if="routeName==='home'" class="home-view"><div class="hero wrap"><div class="eyebrow">TRAINING CAMP / PROBLEM BANK</div><h1>让训练，<br><em>留下可复用的痕迹。</em></h1><p class="hero-copy">按比赛练习，按题目复盘。题面与内部资料只在本机浏览器里解锁。</p><div class="hero-actions"><a class="button primary" href="#contests">浏览比赛 ↓</a><a class="text-link" href="#/admin">管理员入口 ↗</a></div><div class="hero-note">AES-256-GCM · Argon2id · 浏览器内解密</div></div>
  <div id="contests" class="section wrap"><div class="section-heading"><div><div class="eyebrow">CONTESTS</div><h2>训练比赛</h2></div><span class="count">{{index.contests.length}} 场</span></div><p v-if="loading" class="empty-state">正在读取比赛目录…</p><p v-else-if="loadError" class="empty-state error">{{loadError}}</p><div v-else class="table-scroll"><table class="data-table"><thead><tr><th>编号</th><th>比赛名称</th><th>题数</th><th>状态</th></tr></thead><tbody><tr v-for="c in index.contests" :key="c.id" class="clickable" @click="openContest(c)"><td class="mono">{{c.id}}</td><td><a :href="'#/contest/'+c.id">{{c.title}}</a></td><td>{{c.problem_count}}</td><td>{{currentSession && selectedContest?.id===c.id ? '已解锁' : '需要密码'}}</td></tr></tbody></table></div></div>
  <div class="section problem-section wrap"><div class="section-heading"><div><div class="eyebrow">PROBLEM BANK</div><h2>题目索引</h2></div><span class="count">{{visibleProblems.length}} / {{index.problems.length}} 题</span></div><div class="filters"><label class="search-label">编号或题名<input v-model="query" type="search" placeholder="搜索题目…"></label><fieldset><legend>题目类型</legend><label v-for="t in typeOptions" :key="t" class="check-option"><input type="checkbox" :checked="selectedTypes.includes(t)" @change="toggleItem(selectedTypes,t)">{{typeName(t)}}</label></fieldset><fieldset v-if="tagOptions.length"><legend>标签</legend><label v-for="t in tagOptions" :key="t" class="check-option"><input type="checkbox" :checked="selectedTags.includes(t)" @change="toggleItem(selectedTags,t)">{{t}}</label></fieldset><button class="text-link" @click="resetFilters">重置筛选</button></div><div class="table-scroll"><table class="data-table"><thead><tr><th>编号</th><th>题目名称</th><th>类型</th><th>时间</th><th>空间</th><th v-if="index.public_tags || isAdmin">标签</th></tr></thead><tbody><tr v-for="p in visibleProblems" :key="p.id" class="clickable" @click="selectProblem(p)"><td class="mono">{{p.id}}</td><td><a :href="'#/problem/'+p.id">{{p.title}}</a></td><td>{{typeName(p.type)}}</td><td>{{p.time_limit}} ms</td><td>{{p.memory_limit}} KB</td><td v-if="index.public_tags || isAdmin">{{problemTags(p).join('、')}}</td></tr><tr v-if="!visibleProblems.length"><td colspan="6" class="empty-state">没有匹配题目。</td></tr></tbody></table></div></div></section>
  <section v-else-if="routeName==='contest' && routeContest" class="detail-view wrap"><button class="back-link" @click="navigate('/')">← 返回题库</button><div class="detail-hero"><div><div class="eyebrow">CONTEST {{routeContest.id}}</div><h1>{{routeContest.title}}</h1><p>{{routeContest.problem_count}} 道题 · 比赛密码独立授权</p></div></div><div v-if="!currentSession && !isAdmin" class="unlock-panel"><div class="panel-icon">⌑</div><div><h2>输入比赛密码</h2><p>验证成功后，浏览器将在本会话读取本场比赛的说明和题面。</p><form @submit.prevent="unlockContest"><label for="contest-password">比赛密码</label><input id="contest-password" v-model="pass" type="password" autocomplete="off" placeholder="输入密码"><p v-if="unlockError" class="form-error" role="alert">{{unlockError}}</p><button class="button primary" :disabled="unlockBusy">{{unlockBusy?'验证中…':'解锁比赛'}}</button></form></div></div><div v-else class="unlocked-panel"><div class="unlocked-heading"><div><div class="eyebrow">UNLOCKED IN MEMORY</div><h2>比赛资料</h2></div><button class="text-link" @click="lockContest(routeContest.id)">锁定本场</button></div><div v-if="isAdmin && selectedAdminContest" class="manifest-actions"><button class="button" @click="showAdminContestStatement">管理员：显示完整题面</button><button class="button" @click="downloadAdminContestStatement">下载 Markdown</button><button class="button" @click="showAdminContestMd">管理员：显示比赛说明</button><button class="button" @click="showAdminContestReadme">管理员：显示内部备注</button><button class="button primary" @click="downloadContestPackage(routeContest.id)">下载比赛构建包 ZIP</button></div><div v-if="selectedAdminContest?.statementHtml" class="markdown" v-html="selectedAdminContest.statementHtml"></div><div v-if="selectedAdminContest?.contestMdHtml" class="markdown" v-html="selectedAdminContest.contestMdHtml"></div><div v-if="selectedAdminContest?.readmeHtml" class="markdown" v-html="selectedAdminContest.readmeHtml"></div><div v-if="!isAdmin" class="manifest-actions"><button class="button" @click="showContestIntro">显示比赛说明</button><button class="button" @click="showContestStatement">显示完整比赛题面</button></div><div v-if="currentSession.contestHtml" class="markdown" v-html="currentSession.contestHtml"></div><div v-if="currentSession.statementHtml" class="markdown" v-html="currentSession.statementHtml"></div><div class="data-table-wrap"><table class="data-table"><thead><tr><th>题号</th><th>题目名称</th><th>时间</th><th>空间</th><th>输入</th><th>输出</th><th></th></tr></thead><tbody><tr v-for="p in currentSession.problems" :key="p.letter"><td>{{p.letter}}</td><td>{{p.title}}</td><td>{{p.time_limit}} ms</td><td>{{p.memory_limit}} KB</td><td>{{p.file_io ? p.file_io+'.in' : 'stdin'}}</td><td>{{p.file_io ? p.file_io+'.out' : 'stdout'}}</td><td><button class="text-link" @click="showContestProblem(p)">{{p.statementHtml ? '重新载入题面' : '阅读题面'}}</button></td></tr></tbody></table></div><div v-for="p in currentSession.problems" :key="p.letter+'-statement'" v-if="p.statementHtml" class="markdown" v-html="p.statementHtml"></div><template v-if="isAdmin"><div class="admin-tools"><h3>管理员资源</h3><button class="button" @click="downloadContestArchive(selectedAdminContest?.resources?.admin_archive, routeContest.id)">下载整场比赛 ZIP</button><button class="button" @click="downloadRef(currentSession.statement,'statement.md')">下载比赛题面 Markdown</button><button class="button" @click="showContestReadme">显示内部 README</button></div><div v-if="contestReadme" class="markdown" v-html="contestReadme"></div></template></div></section>
  <section v-else-if="routeName==='problem' && routeProblem" class="detail-view wrap"><button class="back-link" @click="navigate('/')">← 返回题库</button><div class="detail-hero"><div><div class="eyebrow">PROBLEM {{routeProblem.id}}</div><h1>{{routeProblem.title}}</h1><p>{{typeName(routeProblem.type)}} · {{routeProblem.time_limit}} ms · {{routeProblem.memory_limit}} KB</p></div></div><template v-if="isAdmin && selectedAdminProblem"><div class="unlocked-panel"><div class="unlocked-heading"><h2>管理员文件浏览</h2><button class="button primary" @click="downloadProblemArchive(selectedAdminProblem.admin_archive)">下载完整题目 ZIP</button></div><p>完整目录已加密打包；清单中的文件路径不会在公开索引中出现。</p><button class="button" @click="showProblemStatement">预览题面</button><div class="file-list"><div v-for="f in selectedAdminProblem.files" :key="f" class="resource-row"><span>⌑</span><strong>{{f}}</strong><button class="text-link" @click="showAdminFile(f)">打开</button><button class="text-link" @click="downloadAdminFile(f)">下载</button></div></div><div v-if="selectedAdminProblem.statementHtml" class="markdown" v-html="selectedAdminProblem.statementHtml"></div><h3 v-if="selectedAdminFile">{{selectedAdminFile}}</h3><div v-if="adminFileKind==='markdown'" class="markdown" v-html="adminFileHtml"></div><pre v-else-if="adminFileKind==='code'"><code>{{adminFileText}}</code></pre><p v-else-if="adminFileKind==='other'" class="empty-state">此文件类型不提供在线预览，可下载查看。</p></div></template><div v-else class="unlock-panel"><div><h2>受保护题目</h2><p>题面需要解锁包含本题的比赛。管理员可在管理入口查看完整目录。</p><a class="button primary" href="#/admin">管理员入口</a></div></div></section>
  <section v-else-if="routeName==='admin'" class="admin-view wrap"><div class="admin-heading"><div class="eyebrow">RESTRICTED AREA</div><h1>管理入口</h1><p>管理员密码独立于比赛密码。解锁后，可浏览文件清单并下载构建包。</p></div><div v-if="!isAdmin" class="unlock-panel admin-panel"><div class="panel-icon">✦</div><div><h2>验证管理员身份</h2><form @submit.prevent="unlockAdmin"><label for="admin-password">管理员密码</label><input id="admin-password" v-model="adminPassword" type="password" autocomplete="off" placeholder="输入密码"><p v-if="adminError" class="form-error" role="alert">{{adminError}}</p><button class="button primary" :disabled="adminBusy">{{adminBusy?'验证中…':'解锁管理资料'}}</button></form></div></div><div v-else class="unlocked-panel"><div class="unlocked-heading"><div><div class="eyebrow">ADMIN CONTENT</div><h2>题库管理资源</h2></div><button class="button" @click="lockAdmin">退出管理员模式</button></div><h3>比赛</h3><div class="table-scroll"><table class="data-table"><thead><tr><th>编号</th><th>比赛</th><th>题数</th><th>动作</th></tr></thead><tbody><tr v-for="c in index.contests" :key="c.id"><td>{{c.id}}</td><td><a :href="'#/contest/'+c.id">{{c.title}}</a></td><td>{{c.problem_count}}</td><td><button class="text-link" @click="navigate('/contest/'+c.id)">打开比赛</button><button class="text-link" @click="downloadContestPackage(c.id)">下载 ZIP</button></td></tr></tbody></table></div><h3>题目与文件</h3><div class="table-scroll"><table class="data-table"><thead><tr><th>编号</th><th>名称</th><th>类型</th><th>限制</th><th>文件</th><th>下载</th></tr></thead><tbody><tr v-for="p in index.problems" :key="p.id"><td>{{p.id}}</td><td><a :href="'#/problem/'+p.id">{{p.title}}</a></td><td>{{p.type}}</td><td>{{p.time_limit}} ms / {{p.memory_limit}} KB</td><td>{{adminContent.problems[String(p.id)]?.files?.join(' · ')}}</td><td><button class="text-link" @click="downloadProblemArchive(adminContent.problems[String(p.id)]?.admin_archive)">单题 ZIP</button></td></tr></tbody></table></div><p class="empty-state">标签：{{adminContent.tag_list?.join('、')}}</p></div></section>
  <section v-else class="detail-view wrap"><h1>未找到页面</h1><a href="#/">返回题库</a></section></main><footer class="footer wrap"><span>训练营 · 只在浏览器内解密</span><span>密码与解密内容不保存在本地</span></footer><div v-if="toast" class="toast" role="status">{{toast}}</div></div>`
}
createApp(App).mount('#app')

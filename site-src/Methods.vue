<script setup>
import { computed, reactive, ref, watch } from 'vue'
import { candidates, fields, methodTitle, readMethods, sealMethod, sources } from './methods.js'
import { issues } from './reviews.js'
import { downloadBytes } from './resources.js'
import Icon from './Icon.vue'

const props = defineProps(['problems', 'problem', 'items', 'secret', 'busy', 'error', 'snapshotAt'])
defineEmits(['refresh'])
const login = ref('')
const entry = reactive({
  id: String(props.problem?.id), source: '', consent: false,
  ...Object.fromEntries(fields.map(([key]) => [key, '']))
})
const posts = ref(null)
const filter = ref('')
const cipher = ref('')
const notice = ref('')
const preparing = ref(false)
const titles = computed(() => new Map(props.problems.map(p => [String(p.id), p.title])))
const visible = computed(() => (posts.value || []).filter(({ entry: e }) =>
  (!props.problem || e.id === entry.id) && (!filter.value || e.source === filter.value)))
const approved = computed(() => candidates(visible.value))
const newIssue = computed(() => {
  const query = new URLSearchParams({ title: methodTitle })
  if (cipher.value.length <= 3500) query.set('body', cipher.value)
  return `${issues}/new?${query}`
})
watch(() => props.items, async (items, _, cleanup) => {
  if (!items) return
  let current = true
  cleanup(() => { current = false })
  const decoded = await readMethods(props.secret, items, props.problems)
  if (current) posts.value = decoded
}, { immediate: true })
watch([login, entry], () => { cipher.value = notice.value = '' })
function choose(event) { location.hash = '/methods/' + event.target.value }
function exportNotes() {
  downloadBytes(JSON.stringify(approved.value, null, 2), 'astra-methods-for-review.json', 'application/json')
}
async function prepare() {
  if (!entry.reflection.trim()) {
    notice.value = '请写下你的感受与理解。'
    return
  }
  preparing.value = true
  try {
    cipher.value = await sealMethod(props.secret, login.value, entry)
    notice.value = ''
  } catch { notice.value = '加密失败，请检查浏览器是否支持 Web Crypto。' }
  finally { preparing.value = false }
}
async function copy() {
  try {
    await navigator.clipboard.writeText(cipher.value)
    notice.value = '已复制密文，请粘贴到新 Issue 的正文中。'
  } catch { notice.value = '请手动复制下方全部密文。' }
}
</script>

<template>
  <div class="title">
    <h1><Icon name="methods" :size="24"/>题目做法</h1>
    <button :disabled="busy" @click="$emit('refresh')">{{ busy ? '加载中…' : '刷新做法' }}</button>
  </div>
  <div class="filters">
    <select aria-label="选择题目" :value="problem?.id ?? ''" @change="choose" :disabled="preparing">
      <option value="">全部题目</option>
      <option v-for="p in problems" :key="p.id" :value="p.id">#{{ p.id }} {{ p.title }}</option>
    </select>
    <a v-if="problem" :href="'#/problem/' + problem.id">查看题目</a>
    <span class="private"><Icon name="lock" :size="14"/> 仅管理员可读写</span>
  </div>
  <p v-if="snapshotAt" role="status">实时更新不可用，显示 {{ snapshotAt.slice(0, 10) }} 构建时的记录；新发布的内容可能尚未收录。</p>
  <p v-else-if="error" role="alert">GitHub 暂时无法读取，请稍后刷新。</p>
  <form v-if="problem" class="panel" autocomplete="off" @submit.prevent="prepare">
    <h2>写下你的思考</h2>
    <p>没做完也可以写。尽量按真实顺序记录，想不起的地方可以留空。</p>
    <fieldset :disabled="preparing">
      <div class="pair">
        <label>记录来源
          <select v-model="entry.source" required>
            <option value="" disabled>请选择</option>
            <option v-for="s in sources" :key="s">{{ s }}</option>
          </select>
        </label>
        <label>发帖用的 GitHub 用户名
          <input v-model.trim="login" required maxlength="39" pattern="[a-zA-Z0-9\-]+" placeholder="填写 @ 后的账号名，填错将无法读取">
        </label>
      </div>
      <label v-for="[k, label, hint] in fields" :key="k" class="writing">
        <span>{{ label }} <small>{{ k === 'reflection' ? '必填' : '选填' }} · {{ entry[k].length }}/2000</small></span>
        <textarea v-model="entry[k]" :placeholder="hint" :required="k === 'reflection'" maxlength="2000" rows="3" spellcheck="false"/>
      </label>
      <label class="consent"><input type="checkbox" v-model="entry.consent">同意将这份记录脱敏后用于整理训练营方法论库</label>
    </fieldset>
    <p>浏览器本地加密题号和正文。GitHub 公开显示账号、时间和密文。请勿在原帖或评论中添加明文。离开页面会清空草稿。</p>
    <button v-if="!cipher" class="primary" :disabled="preparing">加密并准备发布</button>
    <div v-else class="ready">
      <template v-if="cipher.length > 3500">
        <p>长文请先复制密文，再到 GitHub 粘贴到正文。</p>
        <button type="button" @click="copy">复制密文</button>
        <textarea readonly :value="cipher" aria-label="密文" @focus="$event.target.select()"/>
      </template>
      <a class="btn" :href="newIssue" target="_blank" rel="noreferrer">前往 GitHub 确认发布 ↗</a>
      <p>保留标题和密文，使用 @{{ login }} 创建 Issue，返回后点击「刷新做法」。</p>
    </div>
    <p role="status" v-if="notice">{{ notice }}</p>
  </form>
  <p v-else>选择一道题写下你的经历，或展开下面的记录阅读其他人的思路。</p>
  <div class="filters">
    <h2>思考记录{{ posts ? ` · ${visible.length}` : '' }}</h2>
    <select aria-label="筛选来源" v-model="filter">
      <option value="">全部来源</option>
      <option v-for="s in sources" :key="s">{{ s }}</option>
    </select>
    <button v-if="approved.length && !error && !busy" @click="exportNotes">导出方法论候选（{{ approved.length }}）</button>
  </div>
  <p v-if="posts && !visible.length">暂无符合条件的记录。</p>
  <details class="panel" v-for="post in visible" :key="post.number">
    <summary>#{{ post.entry.id }} {{ titles.get(post.entry.id) }} · @{{ post.author }} · {{ post.entry.source }} · {{ post.date.slice(0, 10) }}</summary>
    <template v-for="[k, label] in fields" :key="k">
      <div v-if="post.entry[k].trim()" class="note"><strong>{{ label }}</strong><div>{{ post.entry[k] }}</div></div>
    </template>
    <a :href="'#/methods/' + post.entry.id">同题做法</a> ·
    <a :href="issues + '/' + post.number" target="_blank" rel="noreferrer">加密原帖 ↗</a>
  </details>
</template>

<style scoped>
.panel { padding:20px; margin-top:12px; overflow-wrap:anywhere }
p, small { color:var(--muted) }
p { margin:10px 0 }
select, input { max-width:100%; min-width:0 }
.private { display:flex; gap:5px; align-items:center; color:var(--green) }
fieldset { border:0; padding:0; margin:0; min-width:0 }
.pair { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(100%,270px),1fr)); gap:14px }
label { display:grid; gap:6px; min-width:0 }
.writing, .consent { margin-top:16px }
small { float:right }
textarea { display:block; width:100%; font:inherit; padding:10px; color:inherit; background:var(--bg); border:1px solid var(--line); border-radius:7px; resize:vertical }
.consent { display:flex; align-items:center }
.consent input { min-height:0; accent-color:var(--accent) }
.primary { margin:0; width:auto }
.ready { padding:12px; background:var(--sub) }
.ready textarea { margin:10px 0 }
summary { cursor:pointer; font-weight:600 }
.note { margin:14px 0; white-space:pre-wrap }
strong { color:var(--accent) }
</style>

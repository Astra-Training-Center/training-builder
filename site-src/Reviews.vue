<script setup>
import { computed, ref, watch } from 'vue'
import { issues, reviewUrl } from './reviews.js'
import ScoreReveal from './ScoreReveal.vue'

const props = defineProps(['problems', 'problem', 'posts', 'busy', 'error', 'secret', 'snapshotAt'])
defineEmits(['refresh'])
const difficulty = ref('')
const quality = ref('')
const first = ref('')
const second = ref('')
const notice = ref('')
const login = ref('')
const url = ref('')
let revision = 0
watch([login, difficulty, quality, first, second], () => {
  revision++
  url.value = notice.value = ''
})
function choose(event) {
  location.hash = '/reviews/' + event.target.value
}
const titles = computed(() => new Map(props.problems.map(p => [String(p.id), p.title])))
const visible = computed(() => props.problem
  ? props.posts.filter(post => post.id === String(props.problem.id)) : props.posts)

async function publish() {
  if (!first.value.trim() || !second.value.trim()) {
    notice.value = '请填写两项评分理由。'
    return
  }
  const current = ++revision
  try {
    const result = await reviewUrl(props.secret, login.value, props.problem.id, difficulty.value, quality.value, first.value, second.value)
    if (current === revision) url.value = result
  } catch {
    notice.value = '加密失败，请稍后重试。'
  }
}
</script>

<template>
  <div class="title">
    <h1>题目评价</h1>
    <button :disabled="busy" @click="$emit('refresh')">{{ busy ? '加载中…' : '刷新评价' }}</button>
  </div>
  <div class="filters">
    <select aria-label="选择题目" :value="problem?.id ?? ''"
      @change="choose">
      <option value="">全部题目 · 最新评价</option>
      <option v-for="p in problems" :key="p.id" :value="p.id">#{{ p.id }} {{ p.title }}</option>
    </select>
    <template v-if="problem">
      <ScoreReveal kind="difficulty" :posts="posts ? visible : null" :error="error"/>
      <ScoreReveal kind="quality" :posts="posts ? visible : null" :error="error"/>
    </template>
    <a v-if="problem" :href="'#/problem/' + problem.id">查看题目</a>
    <a v-if="problem" :href="'#/methods/' + problem.id">题目做法</a>
  </div>
  <p v-if="snapshotAt" role="status">实时更新不可用，显示 {{ snapshotAt.slice(0, 10) }} 构建时的评价；新发布的内容可能尚未收录。</p>
  <p v-else-if="error" role="alert">无法获取评价，请稍后重试。</p>
  <form v-if="problem" class="panel" autocomplete="off" @submit.prevent="publish">
    <h2>写评价</h2>
    <p>两项均为 1–10 分。每人每题只统计最新一篇有效的开放帖子。</p>
    <div class="fields">
      <label>难度（1 简单，10 极难）
        <select v-model="difficulty" required>
          <option disabled value="">选择难度</option>
          <option v-for="n in 10" :key="n" :value="n">{{ n }}</option>
        </select>
        <textarea v-model="first" required maxlength="300" rows="4" placeholder="难度评分理由：思考和实现各有多难？"/>
        <small>{{ first.length }}/300</small>
      </label>
      <label>质量（1 较差，10 极佳）
        <select v-model="quality" required>
          <option disabled value="">选择质量</option>
          <option v-for="n in 10" :key="n" :value="n">{{ n }}</option>
        </select>
        <textarea v-model="second" required maxlength="300" rows="4" placeholder="质量评分理由：题意、创意和数据如何？"/>
        <small>{{ second.length }}/300</small>
      </label>
    </div>
    <label>发帖用的 GitHub 用户名
      <input v-model.trim="login" required maxlength="39" pattern="[a-zA-Z0-9\-]+" placeholder="填写 @ 后的账号名，填错将无法读取">
    </label>
    <p>题号、评分和理由在本地加密。GitHub 公开显示账号、时间和密文，请勿添加明文或公开评论。</p>
    <button v-if="!url" class="primary">加密评价</button>
    <template v-else>
      <a class="btn primary" :href="url" target="_blank" rel="noreferrer">前往 GitHub 确认发布 ↗</a>
      <p>请用 @{{ login }} 保留标题和密文创建 Issue，返回后刷新评价。</p>
    </template>
    <p v-if="notice" role="status">{{ notice }}</p>
  </form>
  <p v-else>选择一道题查看平均分或写评价。评分满分为 10 分。</p>
  <template v-if="posts">
    <div v-if="!visible.length" class="notice">暂无评价</div>
    <div v-for="post in visible" :key="post.number" class="panel">
      <div class="title">
        <a :href="'#/reviews/' + post.id">#{{ post.id }} {{ titles.get(post.id) }}</a>
        <a :href="issues + '/' + post.number" target="_blank" rel="noreferrer">@{{ post.author }} · {{ post.date.slice(0, 10) }} · 加密原帖 ↗</a>
      </div>
      <div class="fields">
        <ScoreReveal kind="difficulty" :post="post" :reason="post.reasons[0]"/>
        <ScoreReveal kind="quality" :post="post" :reason="post.reasons[1]"/>
      </div>
    </div>
  </template>
</template>

<style scoped>
.panel { padding:20px; margin-top:16px; overflow-wrap:anywhere }
.fields { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(100%,280px),1fr)); gap:20px }
label { display:grid; gap:8px }
select { max-width:100% }
textarea { width:100%; resize:vertical; font:inherit; background:var(--bg); color:inherit; padding:10px; border:1px solid var(--line); border-radius:7px }
small, p { color:var(--muted) }
p { margin:12px 0 }
small { text-align:right }
.primary { margin-top:0; width:auto }
</style>

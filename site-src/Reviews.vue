<script setup>
import { computed, ref } from 'vue'
import { averages, issues, reviewUrl } from './reviews.js'

const props = defineProps(['problems', 'problem', 'posts', 'busy', 'error', 'snapshot'])
defineEmits(['refresh'])
const difficulty = ref('')
const quality = ref('')
const first = ref('')
const second = ref('')
const notice = ref('')
function choose(event) {
  location.hash = '/reviews/' + event.target.value
}
const titles = computed(() => new Map(props.problems.map(p => [String(p.id), p.title])))
const visible = computed(() => props.problem
  ? props.posts.filter(post => post.id === String(props.problem.id)) : props.posts)

function publish() {
  if (!first.value.trim() || !second.value.trim()) {
    notice.value = '请填写两项评分理由。'
    return
  }
  if ([first.value, second.value].some(text => /^## 质量 /m.test(text.trim()))) {
    notice.value = '请勿在理由中使用保留的「## 质量 」标题。'
    return
  }
  const url = reviewUrl(props.problem.id, difficulty.value, quality.value, first.value, second.value)
  window.open(url, '_blank', 'noopener,noreferrer')
  notice.value = '请在 GitHub 确认创建 Issue，然后回到此页刷新评价。若没有打开新页面，请允许弹窗。'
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
    <strong v-if="problem && posts">{{ averages(visible) }}</strong>
    <strong v-else-if="problem && snapshot">{{ snapshot }}（构建时）</strong>
    <a v-if="problem" :href="'#/problem/' + problem.id">查看题目</a>
    <a v-if="problem" :href="'#/methods/' + problem.id">题目做法</a>
  </div>
  <p v-if="error" role="alert">无法获取最新评价，请稍后重试。<a :href="issues">在 GitHub 查看</a></p>
  <form v-if="problem" class="panel" @submit.prevent="publish">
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
    <p>将以你的 GitHub 账号公开发帖。请勿透露未公开的题面、解法或密码，保留自动生成的标题和分数格式。</p>
    <button class="primary">前往 GitHub 确认发布 ↗</button>
    <p v-if="notice" role="status">{{ notice }}</p>
  </form>
  <p v-else>选择一道题查看平均分或写评价。评分满分为 10 分。</p>
  <template v-if="posts">
    <div v-if="!visible.length" class="notice">暂无评价</div>
    <div v-for="post in visible" :key="post.number" class="panel">
      <div class="title">
        <a :href="'#/reviews/' + post.id">#{{ post.id }} {{ titles.get(post.id) }}</a>
        <a :href="issues + '/' + post.number" target="_blank" rel="noreferrer">@{{ post.author }} · {{ post.date.slice(0, 10) }} · 原帖与回复 ↗</a>
      </div>
      <div class="fields">
        <div v-for="(reason, i) in post.reasons" :key="i">
          <strong>{{ i ? '质量 ' + post.quality : '难度 ' + post.difficulty }}/10</strong>
          <div class="reason">{{ reason }}</div>
        </div>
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
.reason { white-space:pre-wrap; margin-top:6px }
strong { color:var(--accent) }
.fields > :last-child strong { color:var(--green) }
</style>

<script setup>
import { computed, ref } from 'vue'

const props = defineProps({
  kind: { type: String, required: true },
  posts: { type: Array, default: null },
  post: { type: Object, default: null },
  reason: { type: String, default: '' },
  error: { type: Boolean, default: false }
})
const shown = ref(false)
const label = computed(() => props.kind === 'difficulty' ? '难度评分' : '质量评分')
const score = computed(() => {
  if (props.post) return `${props.post[props.kind]}/10`
  if (!props.posts?.length) return '暂无评分'
  const sum = props.posts.reduce((total, item) => total + item[props.kind], 0)
  return `${(sum / props.posts.length).toFixed(1)}/10（${props.posts.length} 人）`
})
</script>

<template>
  <div class="score-reveal">
    <button v-if="!shown" type="button" :disabled="!post && !posts"
      :aria-label="'显示' + label" @click.stop="shown = true">
      显示{{ label }}
    </button>
    <template v-else>
      <strong>{{ label }} {{ score }}</strong>
      <div v-if="reason" class="reason">{{ reason }}</div>
    </template>
    <span v-if="!post && !posts" class="status">{{ error ? '加载失败' : '加载中…' }}</span>
  </div>
</template>

<style scoped>
.score-reveal { display:inline-block; max-width:100%; vertical-align:middle }
button { min-height:30px; padding:4px 9px; font-size:13px }
strong { color:var(--accent) }
.reason { white-space:pre-wrap; margin-top:6px; overflow-wrap:anywhere }
.status { color:var(--muted); margin-left:5px }
</style>

<script setup>
import { ref, shallowRef } from 'vue'
import AdminSite from './AdminSite.vue'
import mark from './astra.svg'
import { jsonAt, decryptEnvelope } from './resources.js'

const admin = shallowRef(null)
const password = ref('')
const error = ref('')
const busy = ref(false)
let generation = 0
try { sessionStorage.removeItem('astra:contests:' + new URL('.', document.baseURI).pathname) } catch {}

function lock() {
  generation++
  admin.value = null
  password.value = error.value = ''
  busy.value = false
}
window.addEventListener('pagehide', lock)

async function login() {
  if (!password.value || busy.value) return
  const current = generation
  const input = password.value
  busy.value = true
  password.value = error.value = ''
  try {
    // The CDN caches data files for 10 minutes; the pointer is tiny, so always fetch fresh.
    const pointer = await jsonAt(`admin-v3.json?v=${Date.now()}`, { cache: 'no-store' })
    const { content } = await decryptEnvelope(pointer.manifest, { password: input })
    if (!content.methods_key || !content.problems || !content.contests) throw Error('Missing admin data')
    if (current === generation) admin.value = content
  } catch {
    if (current === generation) error.value = '管理员密码错误或资料暂时不可用，请重试。'
  } finally {
    if (current === generation) busy.value = false
  }
}
</script>

<template>
  <AdminSite v-if="admin" :admin="admin" @lock="lock"/>
  <main v-else class="site gate">
    <form class="panel login" @submit.prevent="login">
      <h1 class="brand"><img :src="mark" alt="">Astra 算法训练营</h1>
      <p>本站仅限管理员访问，请输入管理员密码。</p>
      <input v-model="password" type="password" required autofocus :disabled="busy"
        autocomplete="current-password" placeholder="管理员密码" aria-label="管理员密码">
      <div v-if="error" role="alert">{{ error }}</div>
      <button class="primary" :disabled="busy">{{ busy ? '验证中…' : '管理员登录' }}</button>
    </form>
  </main>
</template>

<style scoped>
.gate { justify-content:center; padding:20px; background:var(--sub) }
.gate form { width:100%; background:var(--bg) }
</style>

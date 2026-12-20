import { marked } from 'marked'
import DOMPurify from 'dompurify'
import { argon2id } from 'hash-wasm'
import JSZip from 'jszip'

const DATA = new URL('data/', document.baseURI)
const urlFor = (url) => new URL(String(url || '').replace(/^\/+/, ''), DATA).href
const b64 = (v) => Uint8Array.from(atob(v), (c) => c.charCodeAt(0))
async function jsonAt(source, options) {
  const url = typeof source === 'string' ? urlFor(source) : source
  const r = await fetch(url, options)
  if (!r.ok) throw Error(`HTTP ${r.status}`)
  return r.json()
}
async function passwordKey(password, kdf) {
  if (kdf?.name !== 'argon2id') throw Error('Unsupported KDF')
  const raw = await argon2id({ password, salt: b64(kdf.salt), memorySize: Number(kdf.memory_kib || 65536), iterations: Number(kdf.iterations || 3), parallelism: Number(kdf.parallelism || 1), hashLength: 32, outputType: 'binary' })
  return raw
}
async function decryptEnvelope(source, { password, cachedKey }) {
  const env = await jsonAt(source)
  if (env.version !== 1 || env.cipher?.name !== 'aes-256-gcm') throw Error('Unsupported envelope')
  const raw = cachedKey ? b64(cachedKey) : await passwordKey(password, env.kdf)
  const key = await crypto.subtle.importKey('raw', raw, 'AES-GCM', false, ['decrypt'])
  const plain = await crypto.subtle.decrypt({ name: 'AES-GCM', iv: b64(env.cipher.nonce), tagLength: 128 }, key, b64(env.cipher.ciphertext))
  return { content: JSON.parse(new TextDecoder().decode(plain)), raw }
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
async function safeMarkdown(value, attachments = {}, objectUrls = [], pageTitle = null) {
  function blobUrl(blob) {
    const url = URL.createObjectURL(blob)
    objectUrls.push(url)
    return url
  }
  const clean = md(value)
  const parsed = new DOMParser().parseFromString(clean, 'text/html')
  const first = parsed.body.firstElementChild
  if (pageTitle && first?.tagName === 'H1' && first.textContent.trim() === pageTitle.trim()) first.remove()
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
      image.src = blobUrl(new Blob([bytes], { type: mime }))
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
      link.href = blobUrl(new Blob([bytes], { type: 'application/octet-stream' }))
      link.download = pathname.split('/').pop() || 'attachment'
    } catch { link.removeAttribute('href') }
  }
  return parsed.body.innerHTML
}
const downloadBytes = (bytes, name, type = 'application/octet-stream') => {
  const href = URL.createObjectURL(new Blob([bytes], { type })); const a = document.createElement('a'); a.href = href; a.download = name; a.click(); setTimeout(() => URL.revokeObjectURL(href), 1200)
}

async function contestZip(admin, contestId) {
  const contest = admin.contests[contestId]
  const zip = new JSZip()
  const root = zip.folder(`contest-${contestId}`)
  async function addFiles(folder, refs) {
    for (const [name, resource] of Object.entries(refs)) {
      folder.file(name, await decryptResource(resource))
    }
  }
  await addFiles(root, contest.files_resources)
  for (const p of contest.problems) {
    await addFiles(root.folder(`problems/${p.letter}`), admin.problems[p.problem_id].file_resources)
  }
  return zip.generateAsync({ type: 'uint8array', compression: 'DEFLATE' })
}

export { jsonAt, decryptEnvelope, decryptResource, safeMarkdown, textOf, downloadBytes, contestZip }

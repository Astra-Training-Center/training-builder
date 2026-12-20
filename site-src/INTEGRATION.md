# Front-end / builder integration contract

The Vue/Vite client is static. The Python builder publishes public metadata at `data/index.json`, a pointer at `data/admin.json`, and password-wrapped encrypted manifests/resources. Do not add passwords, answer keys, private filenames or plaintext resources to the public index or site source. The deployment workflow uses `--public-tags` so visitors can filter by tag. All titles and tags must be safe to publish. Opening a problem from the catalog requires Admin authorization even after a contest unlock.

## Public index

Clients supporting encrypted reflections load `data/admin-v2.json` with `cache: 'no-store'`. It has the same contents as `data/admin.json` for older clients. The versioned path prevents an old cached pointer from selecting a manifest without `methods_key`. The key belongs only in the encrypted admin manifest and private encrypted build state.

`data/index.json` contains only Guest-approved metadata:

```json
{
  "version": 1,
  "site_title": "Training Archive",
  "public_tags": false,
  "contests": [{"id": 1, "title": "Contest title", "problem_count": 2, "problems": [{"letter":"A","id":12,"title":"Sequence"}], "manifest":"manifests/contests/1-<hash>.enc"}],
  "problems": [{"id":12,"title":"Sequence","type":"default","time_limit":1000,"memory_limit":262144}]
}
```

When called with `--public-tags`, problem records also contain `tags: string[]`. Otherwise, tags are not present in the public index and the encrypted Admin manifest's `tag_list`/per-problem config supplies them after Admin unlock. IDs are unpadded positive integers. `data/admin.json` is deliberately only `{"manifest":"manifests/admin-<hash>.enc"}`. All manifest/resource URLs in manifests are relative to `data/`.

## Password envelope and resources

```json
{"version":1,"kdf":{"name":"argon2id","salt":"BASE64","memory_kib":65536,"iterations":3,"parallelism":1},"cipher":{"name":"aes-256-gcm","nonce":"BASE64","ciphertext":"BASE64"}}
```

Browser and builder agree on Argon2id output (32 raw bytes), a random 12-byte AES-GCM nonce and a 16-byte authentication tag appended to ciphertext. Envelope v1 uses no AES-GCM additional authenticated data for manifests or resources. The browser uses `hash-wasm` Argon2id and Web Crypto AES-GCM. A resource reference is `{"url":"resources/aa/<hash>.enc","key":"BASE64_32_BYTE_RANDOM_KEY","sha256":"...","encrypted_sha256":"..."}`; resource key references only appear in authorized decrypted manifests.

## Decrypted manifests

Contest passwords come from the private contest.yml. Neither the exported configuration nor the Admin file map includes the password value. A Contest manifest contains `contest_id`, `title`, encrypted `contest_md`, encrypted full `statement`, and ordered `problems`; each problem contains `letter`, `problem_id`, title/limits/`file_io`, and resources with `statement` and explicit `attachments` map. A Contest must never receive Admin ZIPs, source, editorial, README, file-list or Admin keys. Markdown images resolve only against that allowlisted attachment map. For combined statement, asset paths are namespaced `problems/<letter>/<relative-path>`; arbitrary Markdown URLs are never fetched/decrypted.

The Admin manifest contains `version`, `problems` keyed by decimal id, `contests` keyed by decimal id and `tag_list`. Problem entries include `config`, `files`, encrypted `file_resources`, reading `resources`, and encrypted `admin_archive` (single-problem ZIP). Contest entries include `config`, `files`, `files_resources`, ordered `problems` entries `{letter,problem_id}`, and resources for internal README, contest statement and contest description. The Admin-only `files_resources["sol.md"]` holds the merged editorials. The browser assembles the contest ZIP with JSZip by decrypting the explicitly indexed Admin resource refs and mapping problem file paths under `problems/<letter>/`; the site does not publish prebuilt contest ZIPs.

Contest reading manifests are pinned in encrypted builder state on first build. Ordinary edits do not replace a Contest's published snapshot; rebuild with `--refresh-contest <id>` only when explicitly approving a historical contest update. Immutable encrypted resource blobs live in the private bank; secret resource keys and locks live in authenticated `state.enc`, encrypted by independent `BUILD_STATE_KEY`.

## Rendering/session rules

Markdown is rendered with `marked`, then sanitized by DOMPurify with explicit safe-tag/attribute allowlists; arbitrary HTML and inline style are disabled. Resource URLs are relative to `data/`. Decrypted text and Admin access stay in page memory. Only the derived contest envelope key is cached in sessionStorage, scoped to the site path and versioned manifest URL. On reload, the current manifest must authenticate and match the contest ID before the lock disappears. Locking one contest clears its session and key. Admin logout clears all sessions and cached keys in this tab. Passwords are never stored. A user who already saw/downloaded plaintext may retain it; static hosting cannot revoke it.

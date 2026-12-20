# Front-end / builder integration contract

The static Vue/Vite client mounts the site only after decrypting the administrator manifest. Do not publish `data/index.json`, `data/scores.json`, contest password envelopes, passwords, private filenames or plaintext resources.

## Admin pointer

Current clients load `data/admin-v3.json` with `cache: 'no-store'`. It has the same contents as `data/admin.json` and `data/admin-v2.json` for older clients. The versioned path prevents an old cached pointer from selecting a manifest without the encrypted issue snapshot. The reflection key and issue snapshot belong only in the encrypted admin manifest; the key also lives in private encrypted build state.

Both pointers contain only `{"manifest":"manifests/admin-<hash>.enc"}`. The decrypted manifest supplies the entire catalog. Only authenticated encrypted review and reflection entries are displayed. GitHub issue metadata remains public.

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

Markdown is rendered with `marked`, then sanitized by DOMPurify. Resource URLs are relative to `data/`. Admin access stays in page memory. Locking unmounts the protected site. No contest credentials are restored. Previously downloaded material cannot be revoked.

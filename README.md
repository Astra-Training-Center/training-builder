# 算法竞赛训练平台

一个面向可信训练团队的纯静态题库/比赛阅览器，不是 OJ，不执行参赛者提交。前端用 Vue 3 + Vite；Python 构建器扫描普通目录、校验 YAML、拼接题面，并仅发布受密码保护的 AES-256-GCM 密文。密码通过 Argon2id 派生密钥；浏览器使用 Web Crypto 本地解密。没有服务器、数据库或上传功能。

## 当前目录

```text
builder/                 Python 加密静态资源构建器
problem-bank/            单独克隆的私有 Git 仓库，公开构建仓库已忽略
site-src/                Vue 前端、Markdown 清洗、筛选和下载
tests/                   构建与加密协议测试
.github/workflows/       CI 测试和组织站点发布工作流
```

公开仓库的单元测试自建临时题库。预览实际比赛前，在项目根目录执行 `git clone https://github.com/Astra-Training-Center/problem-bank.git problem-bank`，已有该目录时跳过。不要用 `git add -f` 将私库放进公开仓库。

## 本地构建与查看

需要 Python 3.10+、Node.js 20+、npm。安装依赖：

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
cd site-src
npm ci
cd ..
```

本地预览使用独立的状态和密钥，避免写入私库的生产状态。以下命令默认在项目根目录执行，生成的值只在当前 PowerShell 会话中生效。再次使用已有本地缓存时需恢复同一组值，或选用新的缓存目录。

```powershell
$env:BUILD_STATE_KEY = python -c "import secrets,base64; print(base64.b64encode(secrets.token_bytes(32)).decode())"
$env:ADMIN_PASSWORD = python -c "import secrets; print(secrets.token_urlsafe(24))"
python -m builder.build --bank problem-bank --site site-src/public --state .training-cache/state.enc --encrypted-archive .training-cache/blobs
npm --prefix site-src run dev
```

如需固定本地管理员密码，可在未设置 `ADMIN_PASSWORD` 时使用已被忽略的 `secrets.json`，格式为 `{"admin_password":"替换为本地高熵密码"}`。比赛密码只从私库的 `contest.yml` 读取。生成静态站点可执行 `npm --prefix site-src run build`，输出位于 `site-src/dist`。

构建器**不会执行任何 `gen.sh`**。前端不保存明文密码/解密内容到 localStorage、IndexedDB 或 URL；解锁数据只存在页面内存。任何已经授权展示的题面仍可被复制或截图，这是静态站点的边界。

## 目录约定

题目目录为 `problem-bank/problems/<正整数>/`，至少有 `problem.yml`、`statement.md`、`gen.sh`。编号不补零、不加字母前缀。题解放 `editorials/*.md`，其余源码/文档按需添加。

`problem.yml` 固定支持：

```yaml
title: Sequence
type: default
time_limit: 1000
memory_limit: 262144
tags: [字符串, 贪心]
file_io: gpt
```

`type` 允许 `default`、`interactive`、`submit_answer`、`communication`；旧题未填时默认 `default`。`tags` 允许任意字符串或空数组。`file_io: ""` 表示 stdin/stdout。不要把编号或额外配置字段放进 YAML。

比赛目录为 `problem-bank/contests/<正整数>/`，至少有：

```yaml
title: Winter Training Round 1
problems: [12, 7, 35]
contest_password: "替换为本场独立的随机密码"
```

`contest.yml` 只含 `title`、有序 `problems` 和单行非空字符串 `contest_password`。建议始终给密码加引号，避免 YAML 将前导零、布尔值或特殊字符解释为其他类型。不要使用重复键或别名。每场密码必须不同，也不能与管理员密码相同。可在本机用 `python -c "import secrets; print(secrets.token_urlsafe(24))"` 生成。

任何能读取私库的人都能看到密码和历史版本。不得把密码写在标题、说明或其他附件中。网站的管理员清单及下载包中的 `contest.yml` 只保留标题和题号，题面重建脚本仍可使用该配置。

比赛说明写 `contest.md`，内部说明写 `README.md`。题号按顺序生成 A、B…、AA…；整场 statement 包含比赛说明、元数据表与题面，不包括 README/题解。

statement 的 Markdown 图片可使用相对路径，但构建器仅加密并授权 statement 中明确引用、且存在于该题目录下的相对图片附件；拒绝路径穿越。外部图片链接不是受控资源，正式题面应使用随题附件。

## 资源加密与增量构建

密码信封版本 1：Argon2id（64 MiB、3 次迭代、并行度 1、随机 16 字节 salt、32 字节派生密钥），AES-256-GCM（随机 12 字节 nonce、128 位 tag、无 AAD，与浏览器 Web Crypto 对接）。每个资源版本使用独立随机 32 字节密钥。Contest manifest 只含该比赛授权所需的题面/附件密钥；Admin 清单由全站 Admin 密码独立封装，含管理员文件索引和 ZIP 资源密钥。错误密码或认证失败只报错，不回退明文。

`BUILD_STATE_KEY` 是专门用于 AES-GCM 加密**构建状态**的独立 32 字节随机密钥，与网站密码不同。不要丢失它：状态中保存资源密钥、内容指纹与比赛锁定清单。生产状态文件 `problem-bank/.training-state/state.enc` 和同目录的 `resources/`、`manifests/` 保存在私库，但不要放公开缓存或公开 artifact。普通改动只重用不变资源密文；内容寻址密文避免 nonce 随机导致的无意义重建。首次构建前准备好状态密钥和可靠备份。

已发布比赛的阅读资源快照锁定在加密构建状态中。题面、顺序或说明修改不会自动改变原有 Contest 密码所解锁的 snapshot；确认修改历史比赛时，显式传入 `--refresh-contest <id>`。资源历史加密 blob 不自动清理，清理前需人工确认没有任何 contest/admin manifest 引用它。

注意：密码重置只能重新加密权限清单；无法收回旧密码持有者已经保存的密钥、旧密文或明文。Admin 密码泄露影响整个题库。密码密文可被离线猜测，请使用高熵密码。

构建器完整打包管理员 ZIP；前端能浏览文件目录，并可解密后下载单题 ZIP。整场比赛 ZIP 在 Admin 浏览器端按比赛映射将已解密文件组装，不生成公开预构建 ZIP。比赛 ZIP 的 `build.sh` 按题号顺序运行每题 `gen.sh`（工作目录是题目目录），再运行小型 Python 题面拼接脚本；需本地 Python 3 与 PyYAML。仅对可信、审核过的题库源码运行脚本。

题目资源包保留普通小文件（包括小型 `.zip`/静态附件），拒绝符号链接、路径穿越以及单文件大于 64 MiB 的资源；忽略 VCS/依赖/显式构建目录、可执行文件/目标文件、`.ans`、常见凭据文件。生成数据建议放 `data/`/`testdata/` 并通过题库 `.gitignore` 排除。不要把真实凭据或生成数据纳入版本控制。

默认 Guest 索引仅发布题号、题名、type、时空限制；tags 仅存于加密 Admin 清单。`--public-tags` 可选择公开标签，但会向 Guest 暴露标签元数据。

## 测试

```bash
python -m unittest discover -s tests -v
python -m compileall -q builder
cd site-src && npm ci && npm run build
```

检查加密输出：发布目录只应包含公开索引、权限指针、密文及静态前端；不能复制私库目录。CI 有基础明文文件名检查，部署前仍需人工审阅所有发布文件。

## GitHub Actions 和首次发布

使用现有的三个仓库即可。部署工作流只从 `training-builder` 的可信 `main` 运行。它先测试、编译前端，再检出私库并将加密资源直接写入构建目录。两个 [GitHub App 安装令牌](https://github.com/actions/create-github-app-token) 分别限于一个目标仓库。默认的 `GITHUB_TOKEN` 只读，无需 PAT。

1. 确认 [problem-bank](https://github.com/Astra-Training-Center/problem-bank) 显示 **Private**，再单独提交并推送私库中的比赛配置。公开仓库不会包含这个嵌套仓库的变动。工作流也会在读取题库前检查可见性。
2. 在 [training-builder-deploy](https://github.com/organizations/Astra-Training-Center/settings/apps/training-builder-deploy) 的 Permissions & events 中给 Repository permissions 下的 Contents 选择 **Read and write**。在 Install App 中确认已安装到 Astra-Training-Center，选择 Only select repositories，只授权 `problem-bank` 和 `astra-training-center.github.io`。如果调整过权限，在组织中批准更新。两个仓库的规则需允许 App 推送到 main。
3. 到 [training-builder 的 Environments](https://github.com/Astra-Training-Center/training-builder/settings/environments) 打开 `github-pages`，限制部署来源为 main 分支，按下表配置。保护构建仓库的 main，仔细审核工作流、构建脚本和依赖的改动。普通 PR 测试不接触私库或部署密钥。
4. 将构建仓库修改推送到 main 后，查看 [Build and deploy training site](https://github.com/Astra-Training-Center/training-builder/actions/workflows/deploy.yml)。也可手动 Run workflow，首次留空 `refresh_contest`。工作流会写回私库加密状态，并向空的 Pages 仓库首次推送 main，之后只更新 `index.html`、`assets/`、`data/` 和 `.nojekyll`。请勿在这些路径手工维护其他文件。
5. 在 [站点仓库的 Pages 设置](https://github.com/Astra-Training-Center/astra-training-center.github.io/settings/pages) 中按照 [GitHub Pages 发布源说明](https://docs.github.com/en/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages-site) 选择 **Deploy from a branch → main → / (root)**，保存。等该仓库 Pages 部署成功后，在 [训练营](https://astra-training-center.github.io/) 验证错误密码、正确密码、管理员访问和下载包。

### github-pages 环境配置

| 类型 | 名称 | 取值 |
| --- | --- | --- |
| Variable | `TRAINING_APP_CLIENT_ID` | App 设置首页的 Client ID。已配置数字 App ID 为 `TRAINING_APP_ID` 时可以沿用，二选一 |
| Secret | `TRAINING_APP_PRIVATE_KEY` | [Private keys](https://github.com/organizations/Astra-Training-Center/settings/apps/training-builder-deploy/key_pairs) 生成的 PEM 文件全文，包含首尾标记和换行。勿填 Client Secret |
| Secret | `ADMIN_PASSWORD` | 单独生成的全站管理员密码 |
| Secret | `BUILD_STATE_KEY` | 32 个随机字节的标准 Base64 编码，首次生成后妥善备份，后续构建沿用 |

可选变量 `PRIVATE_BANK_REPOSITORY`、`PAGES_REPOSITORY` 默认分别为 `Astra-Training-Center/problem-bank`、`Astra-Training-Center/astra-training-center.github.io`。已有同值可保留。仓库名不匹配时会中止。无需配置比赛密码 JSON。

在可信本机分别运行以下命令生成管理员密码和状态密钥，按顺序保存到密码管理器及对应 Environment secrets。不要把输出或私钥发到聊天、提交仓库或放入普通变量。

```powershell
python -c "import secrets; print(secrets.token_urlsafe(24))"
python -c "import secrets,base64; print(base64.b64encode(secrets.token_bytes(32)).decode())"
```

### 日常维护

- 新建比赛或改密只需更新私库。先同步 main，避免与 App 写回的加密状态冲突。推送后手动运行构建，或等待每天 04:23 UTC 的定时任务。单独推送私库不会立即触发另一个仓库的工作流。
- 只换密码时，留空 `refresh_contest`。更改已发布题面时，手动填写比赛编号。新版本移除已替换的密码清单，但历史提交、缓存和已保存的明文无法撤回。
- 若状态解密失败，检查原来的 `BUILD_STATE_KEY` 和私库状态备份。不要直接删除状态。私库中没有被引用的旧加密文件不会被整目录复制到站点。
- 比赛 ZIP 的构建依赖由出题人准备。示例题仅用于测试交互，正式训练前请检查题面、数据与脚本。

# 算法竞赛训练平台

一个面向可信训练团队的纯静态题库/比赛阅览器，不是 OJ，不执行参赛者提交。前端用 Vue 3 + Vite；Python 构建器扫描普通目录、校验 YAML、拼接题面，并仅发布受密码保护的 AES-256-GCM 密文。密码通过 Argon2id 派生密钥；浏览器使用 Web Crypto 本地解密。没有服务器、数据库或上传功能。

## 当前目录

```text
builder/                 Python 加密静态资源构建器
problem-bank/            虚拟示例题库（生产中迁至 Private Repo）
site-src/                Vue 前端、Markdown 清洗、筛选和下载
tests/                   构建与加密协议测试
.github/workflows/       GitHub Pages 构建/发布工作流示例
```

工作目录最初为空，当前没有已配置的 GitHub Organization/远程仓库可供检查；不会擅自创建或公开仓库。示例题 `2` 仅用于演示交互题类型，题面/数据为占位，不可用于正式训练。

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

创建真实随机密码和密钥，不要发到聊天、提交代码或写入公开配置：

```powershell
python -c "import secrets,base64; print('BUILD_STATE_KEY='+base64.b64encode(secrets.token_bytes(32)).decode())"
```

在 PowerShell 当前进程设置以下环境变量（仅示例占位值；不要用于正式站点）：

```powershell
$env:BUILD_STATE_KEY = '<上一步生成的 base64 32 字节随机值>'
$env:ADMIN_PASSWORD = '<高熵 Admin 密码>'
$env:CONTEST_PASSWORDS_JSON = '{"1":"<比赛 1 的独立高熵密码>"}'
python -m builder.build --bank problem-bank --site site-src/public --state .training-cache/state.enc
cd site-src
npm run dev
```

也可在**本地私有且被 `.gitignore` 排除**的 `secrets.json` 中写：

```json
{
  "admin_password": "本地高熵密码",
  "contests": { "1": "本场独立高熵密码" }
}
```

不要提交 secrets.json。构建器会拒绝空密码；正式密码建议随机生成并妥善离线备份。每场比赛密码互相独立；Admin 密码与比赛密码互不派生。

生成静态站点：

```bash
python -m builder.build --bank problem-bank --site site-src/public --state .training-cache/state.enc
cd site-src && npm ci && npm run build
```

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
```

`contest.yml` 只含 `title`、有序 `problems`。比赛说明写 `contest.md`，内部说明写 `README.md`。题号按顺序生成 A、B…、AA…；整场 statement 包含比赛说明、元数据表与题面，不包括 README/题解。

statement 的 Markdown 图片可使用相对路径，但构建器仅加密并授权 statement 中明确引用、且存在于该题目录下的相对图片附件；拒绝路径穿越。外部图片链接不是受控资源，正式题面应使用随题附件。

## 资源加密与增量构建

密码信封版本 1：Argon2id（64 MiB、3 次迭代、并行度 1、随机 16 字节 salt、32 字节派生密钥），AES-256-GCM（随机 12 字节 nonce、128 位 tag、无 AAD，与浏览器 Web Crypto 对接）。每个资源版本使用独立随机 32 字节密钥。Contest manifest 只含该比赛授权所需的题面/附件密钥；Admin 清单由全站 Admin 密码独立封装，含管理员文件索引和 ZIP 资源密钥。错误密码或认证失败只报错，不回退明文。

`BUILD_STATE_KEY` 是专门用于 AES-GCM 加密**构建状态**的独立 32 字节随机密钥，与网站密码不同。不要丢失它：状态中保存资源密钥、内容指纹与比赛锁定清单。状态文件 `.training-cache/state.enc` 和加密资源 `.training-state/`（含 resources/ 与 manifests/）可保存在私库，但不要放公开缓存或公开 artifact。普通改动只重用不变资源密文；内容寻址密文避免 nonce 随机导致的无意义重建。首次构建前准备好状态密钥和可靠备份。

已发布比赛的阅读资源快照锁定在加密构建状态中。题面、顺序或说明修改不会自动改变原有 Contest 密码所解锁的 snapshot；确认修改历史比赛时，显式传入 `--refresh-contest <id>`。资源历史加密 blob 不自动清理，清理前需人工确认没有任何 contest/admin manifest 引用它。

注意：密码重置只能重新加密权限清单；无法收回旧密码持有者已经保存的密钥、旧密文或明文。Admin 密码泄露影响整个题库。密码密文可被离线猜测，请使用高熵密码。

构建器完整打包管理员 ZIP；前端能浏览文件目录，并可解密后下载单题 ZIP。整场比赛 ZIP 在 Admin 浏览器端按比赛映射将已解密文件组装，不生成公开预构建 ZIP。比赛 ZIP 的 `build.sh` 按题号顺序运行每题 `gen.sh`（工作目录是题目目录），再运行小型 Python 题面拼接脚本；需本地 Python 3 与 PyYAML。仅对可信、审核过的题库源码运行脚本。

题目资源包保留普通小文件（包括小型 `.zip`/静态附件），拒绝符号链接、路径穿越以及单文件大于 64 MiB 的资源；忽略 VCS/依赖/显式构建目录、可执行文件/目标文件、`.ans`、常见凭据文件。生成数据建议放 `data/`/`testdata/` 并通过题库 `.gitignore` 排除。不要把真实凭据或生成数据纳入版本控制。

默认 Guest 索引仅发布题号、题名、type、时空限制；tags 仅存于加密 Admin 清单。`--public-tags` 可选择公开标签，但会向 Guest 暴露标签元数据。

## 测试

```bash
python -m unittest discover -s tests -v
python -m py_compile builder/*.py
cd site-src && npm ci && npm run build
```

检查加密输出：发布目录只应包含公开索引、权限指针、密文及静态前端；不能复制私库目录。CI 有基础明文文件名检查，部署前仍需人工审阅所有发布文件。

## GitHub Actions / Pages 部署

在组织中按需求建立 Private `problem-bank` 与 Public builder/site 仓库；Pages 发布仓库应配置为 Pages source。此目录提供的工作流是**需按仓库权限调整的示例，未实际运行部署**：

1. 设置变量 `PRIVATE_BANK_REPOSITORY=org/problem-bank`。
2. 配置最小权限且只读题库所需、可访问该 Private 仓库的 token；当前工作流还会把加密状态推回题库，因此需要该私库的 contents write 权限。建议改用组织批准的 GitHub App 安装令牌并限制仓库范围。题库只允许可信维护者直接提交，workflow 仅受信任的 main push 或手动触发，绝不为 PR 暴露秘密。
3. 设置 Actions Secrets：`PRIVATE_BANK_WRITE_TOKEN`、`ADMIN_PASSWORD`、`BUILD_STATE_KEY`、`CONTEST_PASSWORDS_JSON`。后者是 JSON 对象，例如 `{"1":"高熵密码","2":"另一独立高熵密码"}`。更新比赛无需在 YAML 里维护密码字段。
4. 保存并备份 `BUILD_STATE_KEY`；私库 `.training-state/state.enc` 与 `.training-state/resources/` 作为增量状态存储。不要放 Actions Cache 或公开 Artifacts。
5. 配置 `GITHUB_TOKEN` 的 Pages 权限/Pages environment，手动运行 workflow 验证实际组织 Actions/Pages 使用权限。若私库构建、token 策略或 Organization/Actions 使用规则不允许，改成本地可信机器构建后发布静态产物，不要通过拆分私库来规避限制。

本环境未提供 gh CLI、登录的 GitHub 账户或组织权限，也无法核验当前 Organization 规则/额度；workflow 和 Pages 部署未实际执行。发布失败不会影响尚未部署的现有 Pages 版本，但需要在实际仓库上验证。工作流是可调整的示例，组织需单独创建 secrets/variables 并授予私库读写和 Pages 发布权限；在此之前不能视为已就绪的生产部署。

## 已知限制

- 样例题是虚拟/占位内容，需先用真实题库替换并给所有比赛设置独立 secrets。
- 该工作目录起初为空，没有现成 Git 仓库/Organization，无法创建、连接或发布远程仓库。
- GitHub Actions 对 Private Repo 使用、Pages 发布和组织政策需由仓库管理员确认；工作流权限/token 设计需按具体架构审查。
- ZIP 中 Python/YAML 与每题特殊依赖由出题人自行准备；生成脚本失败会停止，不自动推断处理。
- 静态密码验证允许密文离线猜测；弱密码无法被架构弥补。

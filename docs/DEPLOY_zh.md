# Syllabot 上线步骤清单

这份清单按顺序写了你要点的每一步。三家服务都用免费档：

| 部分 | 放在哪里 | 免费档的限制 |
|---|---|---|
| 前端（Next.js） | Vercel | 一次上传请求最多约 4.5 MB |
| 后端（FastAPI，Docker） | Render | 512 MB 内存；15 分钟没人用就睡着，下次访问要等大约 1 分钟 |
| 数据库（pgvector） | Supabase | 约 500 MB；一周没有访问会被暂停，在后台点 Resume 就能恢复 |

唯一可能花钱的是 Claude API（`SYLLABOT_GENERATOR=claude` 时）。打开之前先在 Anthropic Console 里设好每月上限。

## 0. 先想清楚：什么会公开，什么不会

GitHub 仓库是公开的，网站也挂在公网上，所以课程内容要靠下面几道锁保持私密：

1. **课件不进仓库。** `data/` 整个被 `.gitignore` 挡住了，Docker 镜像里也不会打包课件（`.dockerignore`）。
2. **课件不经过公网服务器上传。** 线上后端默认关掉了 `/upload`（`SYLLABOT_ALLOW_UPLOAD=false`）。课件在你自己电脑上切块，直接写进 Supabase（第 2 步）。
3. **整个网站有密码。** Vercel 上设 `SITE_PASSWORD`，打开网站先弹出登录框。没设密码时网站直接拒绝访问，不会"忘了设就公开"。
4. **后端要令牌。** `/ask`、`/upload`、`/ready`、`/quest`、`/rooms` 都要 `SYLLABOT_API_TOKEN`。令牌只放在 Vercel 的服务器端，浏览器里看不到（所有变量都不以 `NEXT_PUBLIC_` 开头）。
5. **Supabase 的公开接口读不到数据。** Supabase 会把表自动开放成 REST 接口，`anon` 钥匙本来就是公开的。`schema.sql` 给两张表都打开了行级安全（RLS），而且不加任何规则，所以那个接口什么都读不到。后端用的是数据库直连，不受影响。

不要做的事：不要把任何钥匙写进以 `NEXT_PUBLIC_` 开头的变量；不要提交 `.env`；不要在 Supabase 里关掉 RLS 或者加"允许 anon 读取"的规则；想公开展示就换成公开教材（比如 MIT OpenCourseWare），不要用老师的课件。

## 1. 开始前要决定的一件事：用哪个向量模型

线上和你电脑上入库用的模型必须一样（数据库按模型名分开存）。

- `hashing`：不用下载、很省内存，免费档能跑，但检索质量一般。适合先把整条链路跑通。
- `sbert`（`bge-small-en-v1.5`）：检索质量好，但要装 PyTorch，镜像大约多 1 GB，运行时内存会超过 Render 免费档的 512 MB。用它就要选 Render 付费档，或者之后换成更轻的 ONNX 版本（还没做）。

建议先用 `hashing` 上线，跑通后再决定要不要升级。下面的步骤按 `hashing` 写。

## 2. Supabase：建数据库，把课件放进去

1. 打开 supabase.com，用 GitHub 账号登录。
2. 点 **New project**。名字随便（比如 `syllabot`），**Region 选 East US (North Virginia)**，和 Render 放在一起会快一点。数据库密码自己生成一个，**存进密码管理器**，后面要用。
3. 项目建好后，点顶部的 **Connect**，选 **Session pooler**，复制那串 `postgresql://postgres.<项目编号>:[YOUR-PASSWORD]@aws-0-...pooler.supabase.com:5432/postgres`，把 `[YOUR-PASSWORD]` 换成刚才的密码。
   （Render 只能用 IPv4，所以一定要用 Session pooler，不要用 Direct connection。）
4. 在你电脑上的仓库根目录，编辑 `.env`（没有就 `cp .env.example .env`），加上：
   ```
   SUPABASE_DB_URL=上一步那串
   SYLLABOT_VECTOR_STORE=pgvector
   SYLLABOT_EMBEDDER=hashing
   ```
5. 在 `backend/` 里装好依赖，然后建表并检查：
   ```bash
   pip install -r requirements-pg.txt
   python -m syllabot init-db     # 建扩展和表，并打开 RLS，可以重复运行
   python -m syllabot check-db    # 每一行都应该是 [ok]
   ```
   不想用命令行也可以：把 `supabase/schema.sql` 贴进 Supabase 的 **SQL Editor** 运行，再把 `supabase/check.sql` 贴进去运行，每一行的 `ok` 都应该是 `true`。
6. 把课件放进 `data/raw/STATS3A03/`，然后入库：
   ```bash
   python -m syllabot ingest
   ```
   看到 `-> Supabase (pgvector)` 就说明写进去了。

## 3. Render：部署后端

1. 打开 render.com，用 GitHub 账号登录。
2. 点 **New → Blueprint**，选 `Ziyiiiii0718/syllabot` 仓库（第一次要授权 Render 读这个仓库）。Render 会读仓库根目录的 `render.yaml`。
3. 它会让你填三个值：
   - `SUPABASE_DB_URL`：第 2 步那串。
   - `ANTHROPIC_API_KEY`：现在可以留空，先用免费的 extractive 模式。
   - （`SYLLABOT_API_TOKEN` 不用填，Render 会自动生成。）
4. 点 **Apply**，等它构建完（第一次几分钟）。
5. 打开 `https://<你的服务名>.onrender.com/health`，应该看到 `"status":"ok"`、`"vector_store":"pgvector"`、`"auth":true`、`"upload":false`。
6. 在服务页面点 **Environment**，找到 `SYLLABOT_API_TOKEN`，点眼睛图标复制它的值，下一步要用。

## 4. Vercel：部署前端

1. 打开 vercel.com，用 GitHub 账号登录。
2. 点 **Add New → Project**，选 `syllabot` 仓库，点 **Import**。
3. **Root Directory 改成 `frontend`**（这一步最容易漏）。框架会自动识别成 Next.js。
4. 展开 **Environment Variables**，加三个：
   | 名字 | 值 |
   |---|---|
   | `SYLLABOT_API_URL` | `https://<你的服务名>.onrender.com`（结尾不要斜杠） |
   | `SYLLABOT_API_TOKEN` | 第 3 步复制的令牌 |
   | `SITE_PASSWORD` | 你自己定的网站密码 |
5. 点 **Deploy**。

## 5. 验收

1. 打开 Vercel 给的网址，应该先弹出登录框。用户名随便填，密码填 `SITE_PASSWORD`。
2. 打开 `<网址>/api/health`，应该看到 `"chunks":` 后面是一个大于 0 的数。如果是 401，说明两边的令牌不一样；如果是 502，等一分钟再刷新（后端在睡觉）。
3. 回到首页问一个 3A03 的问题，答案下面应该带页码。
4. 用无痕窗口打开网址，不输密码，确认什么都看不到。

## 6. 之后要改东西

- 加课件：放进你电脑上的 `data/raw/`，再跑一次 `python -m syllabot ingest`。线上不用重新部署。
- 打开 Claude 回答：Render 的 Environment 里填 `ANTHROPIC_API_KEY`，把 `SYLLABOT_GENERATOR` 改成 `claude`，保存后会自动重启。
- 改代码：合并进 `main` 后，Render 和 Vercel 都会自动重新部署。
- 换闯关题库：在电脑上跑 `python -m syllabot quest-upload <题库文件>`（见下一节），线上刷新就是新题，不用重新部署。

## 7. 线上闯关：题库和进度放在 Supabase

Render 的硬盘重启就清空，仓库又是公开的，所以线上的闯关题库、进度和房间都存在 Supabase 里
（`quest_banks`、`quest_progress`、`quest_rooms` 三张表，和 chunks 一样开了行级安全）。
只要 Render 上 `SYLLABOT_VECTOR_STORE=pgvector`，后端就自动用 Supabase 存闯关数据，不用加新变量。

在你电脑的 `backend/` 文件夹里（已经 `source .venv/bin/activate`）：

```bash
python -m syllabot init-db                      # 建三张新表，旧数据不动，可以重复跑
python -m syllabot check-db                     # 每行都应该是 [ok]
python -m syllabot quest-upload ~/Downloads/bank.json            # 放到 /quest 页
python -m syllabot quest-upload ~/Downloads/bank.json --room "3A03 Final" --subroom "Unit 4"   # 或放进房间
```

- 题库文件可以是后端格式的 `.json`，也可以直接用闯关小页面的 `questions.js`。
- 想先看看能不能读：加 `--dry-run`，什么都不上传。
- 再上传一次就是整体替换题库，进度保留（题目 id 没变的话，错题本也还在）。
- 线上房间不能在网页上加课件或生成题目（上传是关着的）：在电脑上生成，再用 `--room/--subroom` 上传。
- 题库文件里是课程内容，别放进仓库。

## 常见问题

- **第一次提问要等很久**：Render 免费档睡着了，大约一分钟后就好。
- **Supabase 发邮件说要暂停项目**：一周没有访问会暂停。后台点 **Resume project** 就能恢复，数据还在。
- **上传显示 "Uploads are off"**：这是故意的，见第 0 节。用第 2 步第 6 条在电脑上入库。
- **`check-db` 有 FAIL**：再跑一次 `python -m syllabot init-db`，然后重新检查。
- **闯关页和房间：** 浏览器通过网站自己的 `/api/b/...` 转发到后端，同样要密码和令牌。题库、进度和房间存在 Supabase（第 7 节），重启不会丢。还没上传题库时 `/quest` 显示示例题。
- **闯关页显示 "quest tables aren't in Supabase yet"**：在电脑上跑一次 `python -m syllabot init-db`。
- **网站显示 "SITE_PASSWORD is not set"**：Vercel 里没设密码。设好后在 **Deployments** 里点 **Redeploy**。

## 在本地先试一遍（可选）

```bash
# 后端容器（在仓库根目录）
docker build -f backend/Dockerfile -t syllabot-api .
docker run --rm -p 8000:8000 --env-file .env -e SYLLABOT_API_TOKEN=test syllabot-api

# 前端（frontend/ 里，.env.local 填 SYLLABOT_API_URL=http://localhost:8000、SYLLABOT_API_TOKEN=test、SITE_PASSWORD=随便）
npm install && npm run build && npm start
```

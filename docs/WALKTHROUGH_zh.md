# Syllabot 项目详解：每一步做了什么、为什么这么做

这份文件是给我自己（Ziyi）看的，用来把这个项目从头到尾讲清楚，尤其是面试的时候。
README 是给"想用这个项目的人"看的；这份文件是给"想理解这个项目怎么一步步做出来的人"看的。

技术词都保留英文，因为面试时会用英文说。最后有面试问答和一张中英术语表。

更新到：2026-12-12（main 上的提交 9348356）

---

## 目录

1. 一句话介绍
2. 这个项目要解决什么问题
3. 整体架构：一个问题是怎么被回答的
4. 时间线：一步一步做了什么
   - 第 0 步：选题和计划
   - 第 1 步：项目脚手架（解析、分块、向量化、检索、回答、引用、拒答、API、前端、评测、测试）
   - 第 2 步：Supabase pgvector 向量库（PR #1）
   - 第 3 步：LLM 评分 + bootstrap 置信区间（PR #2）
5. 评测指标逐个解释
6. 现在的状态：做完的、没做的、还没真正验证过的
7. 面试怎么讲：常见问题和回答思路
8. 中英术语表
9. 下一步

---

## 1. 一句话介绍

**中文：** Syllabot 是一个课程问答助手，它只根据我自己的课程资料回答问题，每句话都标出来自哪份文件的第几页；资料里没有的内容，它会直接说"资料里没有"，而不是瞎编。

**English:** Syllabot is a retrieval-augmented Q&A assistant for course materials. It answers only from the student's own lecture notes, cites the exact page for every claim, and refuses when the materials don't cover the question. The focus of the project is measuring retrieval quality properly: a hand-labelled eval set, a baseline, and later a fine-tuned embedding model compared with confidence intervals.

---

## 2. 这个项目要解决什么问题

直接问 ChatGPT 或 Claude 课程问题，有三个毛病：

1. **它不知道我们老师讲的是哪个版本。** 同一个统计概念，不同课本记号不一样（比如 b₁ 还是 β̂₁），考试要按老师的来。
2. **它会编。** 模型不知道的时候也会给出很自信的答案，学生分辨不出来。
3. **没法核对。** 答案没有出处，想翻回课件确认也找不到在哪一页。

所以这个项目的三个核心设计就是对着这三个毛病来的：

| 问题 | 设计 |
|---|---|
| 版本不对 | 只从我上传的课件里找内容（retrieval），模型只能用找到的内容回答 |
| 会编 | 两道"拒答门"（abstention gates）：找不到够相关的内容，或者模型自己判断内容不够，就回答"资料里没有" |
| 没法核对 | 每句话后面标 [lecture_05, p.12] 这样的引用，精确到页 |

另外，这个项目的重点不是"做一个能聊天的网页"，而是**能用数字证明它好不好**：有一套手写的测试题（eval set），能算出检索准不准、引用对不对、该拒答时有没有拒答。这是面试时最能拉开差距的地方。

---

## 3. 整体架构：一个问题是怎么被回答的

```
 课件 PDF / 笔记 ──> 按页解析 ──> 切块 ──> 向量化 ──> 存进向量库
                   (doc_id, page)                       (本地 numpy 或 Supabase pgvector)
                                                              │
 学生的问题 ──> 向量化 ──> 找最像的 k 块 ──> 拒答门 1：最高分 < 阈值？ ──> "资料里没有"
                                              │ 否
                                              v
                              LLM 只根据这几块回答，每句标 [S1] [S2]
                                              │
                         拒答门 2：模型回答 NOT_IN_MATERIALS？ ──> "资料里没有"
                                              │ 否
                                              v
                              把 [S1] 换成 [lecture_05, p.12] 返回给学生
```

分两个阶段：

- **建索引（ingest）**：一次性的。把课件读进来、切小块、每块变成一个向量、存起来。
- **回答（ask）**：每个问题都走一遍。问题也变成向量，在库里找最相似的几块，交给 LLM 回答。

这种"先检索、再生成"的做法叫 **RAG（Retrieval-Augmented Generation，检索增强生成）**。

### 用到的技术

| 部分 | 技术 | 对应文件 |
|---|---|---|
| 解析 PDF | PyMuPDF | `backend/syllabot/ingest/loaders.py` |
| 切块 | 自己写的按段落打包 | `backend/syllabot/ingest/chunking.py` |
| 向量化 | sentence-transformers，基线模型 `BAAI/bge-small-en-v1.5`；测试用离线的 hashing 版 | `backend/syllabot/embeddings.py` |
| 向量库 | 本地 numpy（默认）或 Supabase pgvector | `backend/syllabot/store/` |
| 生成答案 | Claude API（`claude-opus-5-5`），或免费的 extractive 模式 | `backend/syllabot/generation.py` |
| 主流程 | 两道拒答门 | `backend/syllabot/pipeline.py` |
| 后端 | FastAPI（`/ask`、`/upload`、`/health`） | `backend/syllabot/api.py` |
| 前端 | Next.js + TypeScript | `frontend/app/page.tsx` |
| 评测 | 自己写的指标 + LLM 评分 + bootstrap | `backend/syllabot/evaluation.py`、`judge.py`、`stats.py`、`eval/eval.py` |

---

## 4. 时间线：一步一步做了什么

| 日期 | 做了什么 | 在 GitHub 上 |
|---|---|---|
| 2026-12-11 | 选题、写开发计划、建仓库、搭好整个脚手架 | 提交 f72e305 |
| 2026-12-12 | 加 Supabase pgvector 向量库 | PR #1，提交 d470118 |
| 2026-12-12 | 加 LLM 评分和 bootstrap 置信区间 | PR #2，提交 9348356 |

### 第 0 步：选题和计划

**为什么选这个题目：** 原来的项目（个人 dashboard）技术含量不够，而我想找 AI/ML 方向的 co-op。课程问答助手的好处是：

- 用的是我自己真实的数据（STATS 3A03 的课件和答案）
- 能做出可以量化的结果（检索准确率、置信区间），不只是一个 demo
- 后面能接上真正的 ML 工作：微调 embedding 模型（第 2 阶段）

**计划分了几个阶段**（详见 README 的 Roadmap）：

- 第 0 阶段：准备课件，写 20 到 30 道测试题，大约 20% 是资料里答不了的
- 第 1 阶段（MVP）：真实 embedding + Claude 回答 + 能点开引用的页面 + 基线结果表
- 第 2 阶段：自动生成训练问题、挖 hard negatives、微调 embedding 模型，和基线比较
- 第 3 阶段以后：混合检索 + 重排序

**一个重要决定：** 一开始以为要处理手写笔记（Notability 导出的 PDF，没有文字层，需要 OCR）。后来确认我没有自己的手写笔记，老师发的答案是可以直接读出文字的 PDF，所以 OCR 先不做，只留了一个接口（`ocr_page`）。

---

### 第 1 步：项目脚手架（2026-12-11）

目标：**不用 API key、不用下载模型，整条流程就能在一台笔记本上跑通**。这样写测试和调试都很方便，真实的模型只要改环境变量就能换上。

#### 1.1 解析课件：按页读进来

文件：`backend/syllabot/ingest/loaders.py`

- PDF 用 PyMuPDF 一页一页读，每页变成一个 `Page(doc_id, page, text)`。
- `.txt` / `.md` 可以用 `=== page 3 ===` 这样的标记分页。
- `doc_id` 从文件名生成：`"Lecture 5.pdf"` → `lecture_5`，稳定、没有空格。

**为什么按页存：** 引用要精确到页。如果先把整份 PDF 拼成一段文字再切，就不知道每一块来自哪一页了。

**没有文字层的页面：** 一页的有效字符少于 20 个，就标成 `needs_ocr=True`，ingest 结束时会打印出来，而不是悄悄丢掉。这样手写页不会"消失"得没人知道。

#### 1.2 切块（chunking）

文件：`backend/syllabot/ingest/chunking.py`

- 每块大约 800 个字符，按段落打包：段落能放进当前块就放，放不下就开新块。
- 一个段落本身超过 800 字符时，用滑动窗口切开，相邻两块重叠 100 个字符，这样一句话刚好被切断时，两边都还能找到它。
- **块永远不跨页。** 这样每块只有一个页码，引用不会出错。
- 每块的 id 是 `lecture_5:p12:c0`（文件 : 页 : 第几块）。

**为什么要切块：** embedding 模型对短文本效果好，而且 LLM 的输入越短越便宜。整页塞进去会混进很多无关内容，检索变差。

**参数是可以调的：** `SYLLABOT_CHUNK_SIZE`、`SYLLABOT_CHUNK_OVERLAP`。以后有了测试题，可以用评测结果来选。

#### 1.3 向量化（embedding）

文件：`backend/syllabot/embeddings.py`

把一段文字变成一串数字（向量），意思相近的文字，向量也接近。所有向量都做了 L2 归一化（长度变成 1），这样两个向量的点积就等于 cosine 相似度。

有两种 embedder：

1. **HashingEmbedder（离线版）：** 把单词和字符三元组（比如 `#re`、`res`、`esi`）用哈希映射到 1024 维向量里。不用下载任何东西，结果固定，适合测试。效果弱，只是保证流程能跑。
   - 去掉了常见词（the、is、what……），否则它们会淹没真正有意义的词。
   - 字符三元组让 `residual` 和 `residuals` 也能匹配上。
2. **SBERTEmbedder（真实版）：** 用 sentence-transformers 加载 `BAAI/bge-small-en-v1.5`（384 维）。这个模型要求在**问题**前加一句提示语（"Represent this sentence for searching relevant passages: "），但**课件**不加，代码里已经处理了。

**为什么选 bge-small：** 小（下载快、CPU 也能跑）、在检索排行榜上效果好、可以微调。它就是第 2 阶段要微调的基线。

**切换方式：** `SYLLABOT_EMBEDDER=hashing` 或 `sbert`。

#### 1.4 向量库：存和找

文件：`backend/syllabot/store/local.py`

- 本地版本把所有向量存成一个 numpy 数组（`data/index/vectors.npy`），文字和页码存在 `chunks.json`。
- 找的时候直接算问题向量和所有块的点积，取分数最高的 k 个（brute-force）。
- 重新 ingest 同一份文件时，会先删掉它的旧块，不会重复。

**为什么暴力搜索就够：** 一门课大概 1000 到 3000 块，算一次点积只要几毫秒，而且是精确结果，不会漏。近似索引（HNSW）是几十万条以上才需要的。

**安全检查：** 索引里记着是用哪个 embedder 建的。如果建索引和提问用的 embedder 不一样（比如换了模型没重建），程序会直接报错，而不是返回一堆乱七八糟的结果。

#### 1.5 生成答案和引用

文件：`backend/syllabot/generation.py`

- 把找到的几块编号成 `[S1]`、`[S2]`……，连同问题一起发给 Claude。
- system prompt 要求：只用这些摘录回答；每句话后面标上用到的编号；不许用课外知识；如果摘录不够回答，就只回答 `NOT_IN_MATERIALS`。
- 回答回来后，代码把 `[S2]` 换回 `[lecture_05, p.12]`。

**为什么让模型写 [S2] 而不是直接写文件名和页码：** 让模型抄文件名和页码，它可能抄错、编一个不存在的页码。编号是我们自己给的，换回去的时候一定准确；模型写了一个不存在的编号（比如 [S9]），代码会直接忽略。

还有一个 **ExtractiveGenerator**：不调用任何 LLM，直接把最相关的那一块原文当答案返回。用途是没有 API key 也能把整条流程和评测跑通。

#### 1.6 两道拒答门（abstention gates）

文件：`backend/syllabot/pipeline.py` 里的 `QAEngine.ask`

1. **拒答门 1（检索分数）：** 找到的最高相似度低于 `SYLLABOT_MIN_SCORE`（默认 0.15），说明资料里根本没有相关内容，直接回答"资料里没有"，连 LLM 都不用调用，省钱。
2. **拒答门 2（模型判断）：** 找到了内容，但模型读完觉得不够回答，回复 `NOT_IN_MATERIALS`，也返回"资料里没有"。

**为什么要两道：** 第一道便宜但粗糙（相似度高不代表真的能回答）；第二道准但要花一次 API 调用。两个配合起来，既省钱又可靠。

**阈值 0.15 是临时的**，等有了真实测试题，要在 dev 集上调：太高会把能答的题也拒掉（false abstain），太低会让答不了的题也硬答。

#### 1.7 后端 API 和前端

- `backend/syllabot/api.py`（FastAPI）：
  - `POST /ask`：问问题，返回答案、是否拒答、引用、以及找到的原文和分数
  - `POST /upload`：上传一个 PDF 或文本，马上加进索引
  - `GET /health`：看索引里有多少块、用的什么 embedder
- `frontend/app/page.tsx`（Next.js + TypeScript）：一个页面，可以上传文件、输入问题、看答案和来源。

还有命令行：`python -m syllabot ingest`、`python -m syllabot ask "..."`。

#### 1.8 评测框架（最重要的部分）

文件：`backend/syllabot/evaluation.py`、`eval/eval.py`、`eval/questions.example.csv`

测试题是一个 CSV，每行一道题：

| 列 | 意思 |
|---|---|
| question | 学生会怎么问 |
| gold_doc / gold_pages | 正确答案在哪份文件的哪几页（人工标注） |
| answer_key | 简短的标准答案 |
| answerable | 资料能不能回答（约 20% 写 no，用来测拒答） |
| difficulty | verbatim（和课件用词一样）/ paraphrase（换了说法）/ multi_page（要跨页） |
| split | dev（用来调参）或 test（留到最后才看，避免"对着答案调"） |

**为什么要分 dev 和 test：** 如果一边看 test 的分数一边调阈值、调 chunk 大小，最后报的分数就是偏高的，等于作弊。test 只在最后跑一次。

**学术诚信：** 测试题里不放作业题和考试题。

#### 1.9 测试

`backend/tests/` 下的 pytest。第 1 步结束时有 15 个测试，覆盖解析、切块、检索、引用解析、拒答、API、评测指标。全部离线运行。

---

### 第 2 步：Supabase pgvector 向量库（PR #1，2026-12-12）

**为什么要做：** 本地 numpy 索引只能在一台电脑上用。做成网站给别人用，需要一个在云上的数据库。Supabase 是免费的 Postgres，带 pgvector 插件，可以在数据库里直接做向量搜索。

**做了什么：**

- `supabase/schema.sql`：两张表。
  - `documents`：每份文件一行。
  - `chunks`：每块一行，主键是 `(chunk_id, embedder)`。
- `backend/syllabot/store/pgvector.py`：和本地版完全一样的接口（`add`、`search`、`save`），所以主流程一行都不用改，只要设 `SYLLABOT_VECTOR_STORE=pgvector`。
- `python -m syllabot init-db`：自动建表，可以重复运行不会出错。

**几个设计决定（面试时可以讲）：**

1. **同一个数据库可以同时存多个 embedding 模型的向量。** 主键里有 `embedder`，查询时先按 embedder 过滤。这样第 2 阶段的基线模型和微调模型可以放在同一个库里，用同样的数据比较。
2. **向量列没有固定维度。** bge-small 是 384 维，hashing 是 1024 维，以后的模型可能又不一样。每行额外存一个 `dim`，查询时同时按 embedder 和 dim 过滤，所以不同维度的向量永远不会被拿来比较。
3. **没有加 HNSW 近似索引。** 一门课几千块，精确搜索几毫秒，还不会漏结果。schema 里写了以后数据变多时怎么加。
4. **写入是一个事务（transaction）。** 重新导入一份文件时，删旧块和插新块要么全成功、要么全不变，不会出现一半新一半旧。
5. **只依赖 psycopg。** 向量用文本格式 `'[0.1,0.2,...]'::vector` 传进去，不需要额外装 `pgvector` 的 Python 包。
6. **评测永远不写 Supabase。** `eval.py --index-from` 会建一个临时的本地索引，做实验不会污染线上数据。

**测试：** 没有数据库时，需要数据库的测试会自动跳过；在本地 Postgres 16 + pgvector 上跑过完整测试，全部通过。

**还没做：** 没有在真正的 Supabase 项目上试过（需要我建一个 Supabase 项目，把连接字符串放进 `.env`）。

---

### 第 3 步：LLM 评分 + bootstrap 置信区间（PR #2，2026-12-12）

**为什么要做：** 原来的评测只能看"检索对不对、引用对不对"，没法判断"答案本身对不对"。而且测试题只有 30 道左右，一个数字比如 recall@5 = 0.80 波动很大，不能直接拿来说"A 比 B 好"。

#### 3.1 LLM 评分（LLM-as-judge）

文件：`backend/syllabot/judge.py`

让另一个 Claude 调用当"阅卷老师"。它看四样东西：问题、我写的标准答案（answer_key）、系统找到的课件摘录、系统给的答案。然后打两个分：

1. **correctness（正确性）：** 和标准答案比，correct = 1 分，partially_correct = 0.5 分，incorrect = 0 分。
2. **faithful（忠实度）：** 答案里的每个说法是不是都能在摘录里找到。只对照摘录，不用模型自己的知识判断。这个指标专门抓"编造"（hallucination）。

**几个设计决定：**

- **默认关闭。** 不开的时候不调用 API、不花钱、不需要 key，原来离线跑的测试全部照常。要用就加 `--judge claude`。
- **可插拔（pluggable）。** 任何有 `grade(...)` 方法、返回 `JudgeVerdict` 的对象都能当评分器。测试里用的就是一个假的评分器，不用真的调 API。
- **结构化输出（structured outputs）。** 要求模型必须返回符合固定 JSON 格式的结果（reasoning、correctness、faithful），不会出现解析不了的自由文字。
- **评分器拒绝或出错时，这道题跳过，不算错。** 并且单独统计跳过了几道，结果里看得到。
- **answer_accuracy 是端到端的：** 在所有"能回答"的题上平均。如果系统把一道能答的题错误地拒答了，这道题记 0 分。这样拒答太多会直接拉低准确率，不会被掩盖。
- **faithfulness 只在评过分的答案上平均。**
- 每道题的评分和理由都存进结果 JSON，可以人工抽查。

**重要提醒：** LLM 评分本身也可能出错。正式报数字之前，要人工抽查大约 20 条评分，看自己是否同意。如果经常不同意，先改 answer_key 或评分 prompt。

#### 3.2 Bootstrap 置信区间

文件：`backend/syllabot/stats.py`

**思路：** 每个指标都是"每道题一个数，再取平均"。比如 recall@5 就是每道题记 1（正确页在前 5 个里）或 0，再平均。

Bootstrap 的做法：
1. 从 n 道题里**有放回地**随机抽 n 道（有的题会被抽到好几次，有的一次都没有）
2. 在这批题上重新算平均值
3. 重复 2000 次，得到 2000 个平均值
4. 把它们排序，取第 2.5% 和第 97.5% 位置的值，就是 95% 置信区间

**怎么理解：** "如果换一批类似的题，这个数字大概会在这个范围里变动。" 两个系统的区间重叠很多，就不能说谁更好。

**举个数字的例子：** 30 道题里 24 道答对，recall = 0.80，95% 区间大约是 [0.63, 0.93]。范围很宽，这就是为什么只报 0.80 不够。

**细节：**
- 随机种子固定（seed = 0），同样的输入每次跑出来的区间完全一样，可以复现。
- `--bootstrap 0` 可以关掉。
- 如果每道题结果都一样（比如全对），区间宽度是 0。这只说明样本里没有波动，不代表结果绝对确定。

**还没做：** 比较两个系统时，更好的方法是 **paired bootstrap**：在同一批题上算"A 减 B"的差，再对差做 bootstrap。这比比较两个独立的区间更灵敏。第 2 阶段比较基线和微调模型时会需要。

**测试：** 新增 11 个测试（bootstrap 的数学性质、评分器的请求格式和拒绝处理、评测流程里的评分统计）。现在一共 30 个通过、3 个跳过（需要数据库的那几个）。评分器只用模拟的 HTTP 请求测过，还没真正调过 API。

---

## 5. 评测指标逐个解释

| 指标 | 怎么算 | 越高越好？ | 衡量什么 |
|---|---|---|---|
| recall@k | 正确页出现在前 k 个检索结果里的题目占比（只算能回答的题） | 是 | 检索能不能找到对的地方 |
| MRR | 每道题算 1 / (第一个正确结果的排名)，找不到记 0，再平均 | 是 | 对的结果排得够不够靠前 |
| abstain rate (unanswerable) | 答不了的题里，系统正确拒答的占比 | 是 | 会不会"不懂装懂" |
| false abstain rate (answerable) | 能答的题里，系统错误拒答的占比 | 否，越低越好 | 是不是太保守 |
| citation precision | 系统引用的页里，有多少是正确页 | 是 | 引用准不准 |
| citation recall | 正确页里，有多少被系统引用了 | 是 | 引用全不全 |
| answer accuracy | LLM 评分的正确性平均分（错误拒答记 0） | 是 | 答案本身对不对 |
| faithfulness | LLM 评分认为完全有出处的答案占比 | 是 | 有没有编造 |

MRR 的例子：三道题，正确结果分别排第 1、第 3、没找到 → MRR = (1 + 1/3 + 0) / 3 ≈ 0.44。

**abstain rate 和 false abstain rate 是一对矛盾：** 调高拒答阈值，前者变好、后者变差。调阈值就是在这两个之间找平衡。

---

## 6. 现在的状态

**已经做完并测过的：**
- 整条 RAG 流程（解析、切块、向量化、检索、带引用回答、两道拒答门），在示例文件上离线跑通
- FastAPI 后端和 Next.js 前端（`next build` 通过）
- pgvector 向量库（在本地 Postgres + pgvector 上测过）
- 评测框架：检索、拒答、引用指标，LLM 评分，bootstrap 置信区间
- 30 个自动测试通过

**还没做的：**
- 放进真实的 STATS 3A03 课件
- 写真实的测试题（目前只有 6 道示例题，是在示例笔记上写的）
- 用真实 embedding（bge-small）和 Claude 跑出基线结果
- 调拒答阈值
- 点击引用直接打开 PDF 那一页
- 第 2 阶段：微调 embedding 模型

**写了但还没在真实环境里验证过的：**
- Claude 生成答案（`SYLLABOT_GENERATOR=claude`）：还没用真实 key 跑过
- LLM 评分（`--judge claude`）：只用模拟请求测过
- Supabase：没有在真实的 Supabase 项目上跑过

**面试时一定要注意：** 现在还没有任何真实数据上的结果数字。不要说"我的系统 recall@5 达到了 xx"。可以说"我搭好了评测框架，下一步是在真实课件上跑出基线"。等真的跑出数字再写进简历。

---

## 7. 面试怎么讲：常见问题和回答思路

每个问题给了中文要点和一段英文参考说法。英文不用背原句，记住要点，用自己的话说。

### Q1. Tell me about this project.（介绍一下这个项目）

要点：解决什么问题 → 怎么做的 → 重点在评测。

> I built a course Q&A assistant for my statistics course. The problem with asking a general chatbot is that it doesn't know what my professor taught, it can make things up, and you can't check its answers. So my system only answers from my own lecture materials, cites the exact page for every sentence, and refuses when the materials don't cover the question. It's a RAG pipeline: I split the PDFs by page into chunks, embed them, retrieve the most similar chunks for a question, and Claude answers only from those chunks. The part I focused on most is evaluation: I built a labelled question set, retrieval and citation metrics, an LLM judge for answer correctness, and bootstrap confidence intervals, so I can actually measure whether a change makes it better.

### Q2. Why did you split documents by page?（为什么按页切）

> Because citations need a page number. If I joined the whole PDF into one string before chunking, I'd lose track of which page each chunk came from. So chunks never cross a page boundary, and every chunk carries exactly one page number.

### Q3. How do you stop it from hallucinating?（怎么防止编造）

要点：两道拒答门 + 只用摘录 + 引用编号 + faithfulness 指标。

> Three ways. First, two abstention gates: if the best retrieval score is below a threshold, it doesn't call the LLM at all; and if the model reads the excerpts and decides they aren't enough, it returns a special token and the system says "not in the materials". Second, the model has to cite numbered sources like [S1], and I map those numbers back to pages in code, so it can't invent a page number. Third, I measure it: the LLM judge checks whether every claim in the answer is supported by the retrieved excerpts, which gives a faithfulness score.

### Q4. Why does the model cite [S1] instead of the file name?（为什么用编号）

> If you ask the model to copy file names and page numbers, it sometimes gets them wrong or invents one. The numbers are assigned by my code, so mapping them back is always exact, and an invalid number like [S9] is just ignored.

### Q5. How do you evaluate it?（怎么评测）

要点：手写测试题，有 gold 页和标准答案，20% 是答不了的；分 dev/test；多个指标；置信区间。

> I write a labelled question set where each question has the gold document and pages and a short reference answer. About 20% are questions the materials can't answer, to test refusal. I split it into dev for tuning and test, which I only run at the end, so I'm not tuning on the test set. For retrieval I use recall@k and MRR; for answers, refusal rates, citation precision and recall, and an LLM judge for correctness and faithfulness. Every metric gets a bootstrap 95% confidence interval.

### Q6. What is bootstrap and why do you need it?（bootstrap 是什么，为什么要用）

> With only around 30 questions, a single number like 0.80 is noisy. Bootstrap resamples the questions with replacement many times, say 2000, recomputes the metric each time, and takes the middle 95% as the interval. If two systems' intervals overlap a lot, I can't claim one is better. For comparing two systems on the same questions, a paired bootstrap on the difference is tighter, and that's what I'll use for the fine-tuning comparison.

（这题和我的统计辅修直接相关，可以顺便提一下。）

### Q7. Can you trust an LLM judge?（LLM 评分可靠吗）

> Not blindly. I give it the reference answer and the retrieved excerpts, force a structured verdict, and grade correctness and faithfulness separately. If the judge refuses or fails on an item, that item is skipped and counted rather than scored as wrong. And before I report judge numbers, I hand-check about 20 verdicts to see if I agree with them.

### Q8. Why pgvector instead of a dedicated vector database?（为什么用 pgvector）

> One course is a few thousand chunks, so I don't need a specialised vector database. Supabase gives me a free Postgres with pgvector, and I keep my documents and vectors in one place with normal SQL and transactions. I keyed rows by chunk and embedding model, so the baseline and the fine-tuned model can live in the same database and be compared on the same data. I also skipped an approximate index because exact search over a few thousand rows takes milliseconds and never misses results.

### Q9. Why does everything run offline by default?（为什么默认离线）

> So the tests and the whole pipeline run with no API key and no model download. There's a hashing embedder and an extractive generator that make the pipeline deterministic and free. Real models are switched on with environment variables. That made it easy to test every piece, and it means anyone can clone the repo and run it.

### Q10. What would you do next / what's hard about it?（下一步是什么，难点在哪）

> Next is running a real baseline on my course materials and tuning the refusal threshold on the dev set. After that, the ML part: generate synthetic training questions from the materials, mine hard negatives, fine-tune the embedding model, and compare BM25, the baseline and the fine-tuned model with confidence intervals. The hard part is that a small eval set gives wide intervals, so the improvement has to be real to show up.

### 被问到"这是你自己写的吗？"

诚实地说：这个项目我是和 AI 编程助手一起做的。我决定了做什么（用自己的真实课程数据、做成能量化结果的 AI/ML 项目、先做评测），审阅并合并了每个 PR，并且能讲清楚每一部分代码在做什么、为什么这样设计。面试官更在意的是你能不能讲清楚每个设计为什么这样做，这份文件就是为这个准备的。

---

## 8. 中英术语表

| 英文 | 中文 | 一句话解释 |
|---|---|---|
| RAG (Retrieval-Augmented Generation) | 检索增强生成 | 先找资料，再让模型根据资料回答 |
| ingest | 导入、建索引 | 把文件读进来、切块、向量化、存起来 |
| chunk / chunking | 块 / 切块 | 把长文本切成小段 |
| overlap | 重叠 | 相邻两块共享的字符，防止一句话被切断后找不到 |
| embedding | 向量表示 | 把文字变成一串数字，意思近的文字数字也近 |
| embedder | 向量化模型 | 做 embedding 的模型 |
| cosine similarity | 余弦相似度 | 两个向量方向有多接近，1 是一样，0 是无关 |
| L2 normalisation | L2 归一化 | 把向量长度变成 1 |
| vector store / vector database | 向量库 | 存向量、按相似度查找的地方 |
| top-k retrieval | 取前 k 个 | 找最相似的 k 块 |
| brute-force / exact search | 暴力搜索 / 精确搜索 | 和每一条都算一次相似度 |
| HNSW / approximate nearest neighbour | 近似最近邻索引 | 数据很多时用来加速，但可能漏结果 |
| abstention / refusal | 拒答 | 资料里没有就说没有 |
| threshold | 阈值 | 低于这个分数就拒答 |
| citation | 引用 | 标出答案来自哪一页 |
| hallucination | 幻觉、编造 | 模型说了资料里没有的东西 |
| faithfulness / groundedness | 忠实度 | 答案的每句话是否都有出处 |
| eval set | 测试题集 | 带标准答案的题目，用来打分 |
| gold label | 标准答案 / 正确标注 | 人工标的正确页和答案 |
| dev / test split | 开发集 / 测试集 | dev 用来调参，test 留到最后 |
| recall@k | 前 k 召回率 | 正确页在前 k 个结果里的比例 |
| MRR (Mean Reciprocal Rank) | 平均倒数排名 | 正确结果排得越前越高 |
| precision / recall | 精确率 / 召回率 | 引用的里面有多少对 / 对的里面引用了多少 |
| LLM-as-judge | 用 LLM 评分 | 让另一个模型当阅卷老师 |
| structured outputs | 结构化输出 | 强制模型按固定 JSON 格式回答 |
| bootstrap | 自助法 | 有放回重抽样，估计结果的波动范围 |
| confidence interval (CI) | 置信区间 | 结果可能变动的范围 |
| paired bootstrap | 配对自助法 | 在同一批题上比较两个系统的差 |
| baseline | 基线 | 用来比较的起点方法 |
| fine-tuning | 微调 | 在自己的数据上继续训练一个模型 |
| hard negatives | 难负例 | 看起来很像但其实不对的段落，用来训练模型分辨 |
| BM25 | 关键词检索算法 | 传统的按词匹配打分的方法 |
| reranking | 重排序 | 先粗找，再用更强的模型重新排一遍 |
| transaction | 事务 | 一组数据库操作要么全成功要么全不做 |
| pluggable | 可插拔 | 换一个实现不用改其他代码 |

---

## 9. 下一步

按优先级：

1. **放真实资料（第 0 阶段）：** 把 STATS 3A03 的课件和老师发的答案 PDF 放进 `data/raw/STATS3A03/`，跑 `python -m syllabot ingest`，看有没有需要 OCR 的页。
2. **写测试题：** 先写 20 到 30 道，大约 20% 是资料里答不了的，分好 dev 和 test。
3. **跑基线：** 装真实 embedding（`pip install -r backend/requirements-ml.txt`，`SYLLABOT_EMBEDDER=sbert`），配 Claude key，跑 `python eval/eval.py --judge claude`。人工抽查约 20 条评分。
4. **调拒答阈值：** 只在 dev 集上调。
5. **把基线结果表写进 README：** 这时才有可以写进简历的数字。
6. **第 2 阶段：** 微调 embedding 模型，和 BM25、基线比较，用 paired bootstrap。

每完成一步，就在这份文件的第 4 节后面加一段"第 N 步"，写清楚做了什么、为什么、结果是什么。

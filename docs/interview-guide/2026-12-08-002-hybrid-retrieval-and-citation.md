# 02 · 工业手册混合检索、条款级证据门控与在线溯源闭环

> **面试核心卖点**：不是“PDF 固定切 500 字 + 塞进向量库取 Top-5”的通用玩具 RAG，而是面向工业故障排查的**结构化语义分段 + 双语概念倒排 + 本地向量熔断降级 + RRF 融合 + 条款级证据门控（含越界硬拒答）+ 38 题盲测定量取舍 + HTTP 206 按页溯源闭环**。

---

## 1. 为什么通用 RAG 在工业手册场景会失效？

在西门子 SINAMICS G120 列表手册（942 页英文技术手册，如 `A5E33839529 · 02/2023`）上，通用 RAG 面临 4 个典型翻车点：
1. **固定字数切块破坏归属关系**：一个故障码条目（如 `F30002`）跨页分布，固定切块会把 `Cause` 和故障码标题切散，导致检索回来不知道属于哪个码、也不知道确切 PDF 页码。
2. **中英跨语言 + 口语表达鸿沟**：手册是英文专业术语（`DC link overvoltage`, `ramp-down`, `motor stalled`），而现场工程师常问中文口语（“急刹时母线电压往上窜怎么回事”“测温头断线报什么码”），纯关键词几乎全漏。
3. **语义相近但极性相反误召回**：纯向量检索中，“过压（overvoltage）”与“欠压（undervoltage）”、“故障（Fxxxx）”与“报警（Axxxx）”向量余弦相似度极高，极易张冠李戴。
4. **困难负例硬编答案**：当用户问“变频器保修几年 / 价格多少 / 昨天跳闸几次”这类手册里根本没有的问题时，通用 Top-K 向量检索总会硬凑几个最像的段落塞给大模型，诱发幻觉。

---

## 2. 端到端检索与溯源架构

```mermaid
flowchart LR
    PDF["942页英文列表手册 PDF"] --> Parser["结构化解析 (parser.py)<br/>layout模式 + 4.2节按码与语义角色分段"]
    Parser --> SQLite["SQLite 关系型倒排 (index.py)<br/>manuals / entries / passages / postings(kw + concept)"]
    Parser --> VecBuild["离线/异步向量化 (vectors.py)<br/>qwen3-embedding:8b + 断点续建 → .npz"]

    Query["用户问题 (中文口语 / 故障码 / 参数号)"] --> Route["路由与范围过滤 (tools.py)<br/>设备系列 / 控制单元 / 固件 / 多版次消歧"]
    Route --> Exact["精确查码路径<br/>lookup_drive_code"]
    Route --> Hybrid["混合检索路径 (search_manual)"]

    Hybrid --> RulePath["规则路: SearchPlan / EvidenceRulePlan<br/>双语概念 + 参数号(+10) + 反义极性过滤"]
    Hybrid --> VecPath["向量路: VectorSearch<br/>指令模板 + L2点积 + 熔断器(_Circuit)"]
    RulePath --> RRF["RRF 融合 (k=20)<br/>含规则领跑救援 + 向量故障透明降级"]
    VecPath --> RRF
    RRF --> Gate["条款级证据门控 (evidence.py)<br/>60+口语映射 + 10类越界拒答 + ≤280字精准摘录"]
    Gate --> Cite["引用输出: doc_no / edition / sha256 / pdf_page"]
    Cite --> Resolve["v5.4 三级在线解析 (/manuals/resolve)<br/>元数据 → SHA256桥接 → 基线原件"]
    Resolve --> Viewer["前端 PDF.js + HTTP 206 Range 按页加载"]
```

---

## 3. 核心实现逐层拆解

### 3.1 结构化 PDF 解析与分段（`importer.py`、`parser.py`）
- **保留版面布局**：使用 `pypdf.PdfReader(..., extraction_mode="layout")` 保留列表手册的分栏对齐，通过 PDF 书签自动定位 `4.2 List of faults and alarms` 页码区间（也支持手动指定页段）。
- **剥离噪音**：`_running_header` 滤除页眉、章节标题行和孤立页码。
- **按“故障码 × 语义角色 × 精确页码”切分**：
  - 匹配条目头 `^([A-Z][0-9]{5})(?: \(([A-Z, ]+)\))?[ \t]{2,}(.+)$`，只保留 `F`（故障）和 `A`（报警），拒绝重复编码；
  - 将每条切分为带**精确 1-based `pdf_page`** 的 `Passage(kind, page, text)`：`title`、`message_class`、`reaction`、`acknowledge`、`cause`、`remedy`，以及子标题 `diagnostic_value`（如 `r0949` 故障值）和 `cross_reference`（`See also:`）。
- **版本元数据严格绑定（`ManualEdition`）**：每份入库手册强制记录 `document_number`、`edition`、`language`、`device_series`、`control_units`、`firmware_versions` 和原始 PDF 的 `sha256`。

### 3.2 规则路：自定义 SQLite 关系型倒排索引（`index.py`、`retrieval.py`）

> **面试避坑提醒**：如果你被问“全文检索是不是用的 SQLite FTS5 / BM25？”，**准确回答不是！** TuAgent 实现的是**自定义的 SQLite 关系型倒排表**，专门为“工业中英概念 + 精确参数号 + 极性排除”定制。

- **Schema 设计（`manuals.sqlite3`，`PRAGMA user_version = 1`）**：
  - `manuals`（文档元信息 + `sha256`）
  - `entries`（`WITHOUT ROWID`，主键 `(manual_id, code)`，供 `lookup_drive_code` 毫秒级精确查码）
  - `passages`（保留 `code`、`page`、`kind`、`text`，可检索类型为 `title/cause/remedy/diagnostic_value/cross_reference`）
  - `postings(term, passage_id) WITHOUT ROWID`（聚簇倒排表）
- **双命名空间词项（`index_terms`）**：
  - `kw:<word>`：NFKC 归一化、去英文停用词的字面词项；
  - `concept:<name>`：**13 组中英双语工业领域概念正则**（`dc_link`、`overvoltage`、`undervoltage`、`deceleration`、`regeneration`、`braking_resistor`、`supply_voltage`、`phase_loss`、`motor_overtemperature`、`blocked_motor`、`torque_limit`、`overload`、`temperature_sensor`），在入库和查询两端统一对齐中英文概念！
- **确定性打分与关键规则（`SearchPlan.rank` & `EvidenceRulePlan.rank`）**：
  - **反义极性硬过滤**：`_OPPOSITES = {"overvoltage": "undervoltage", "undervoltage": "overvoltage"}`。查过压时，标题命中欠压概念的候选直接给 `0` 分排除！
  - **关联概念扩展**：`_RELATED` 将“减速（`deceleration`）”与“再生回馈（`regeneration`）”互相关联。
  - **意图加权**：识别 `cause`（原因/为什么）和 `remedy`（排查/核查/处理），段落 `kind == intent` 额外 `+4` 分。
  - **参数号精准提权**：在 `EvidenceRulePlan.rank` 中，匹配到工业参数号（`[pr]\d{4}(?:\[\d+\])?`，如 `p0604`、`r0949`）每项直接 **`+10` 分**！
- **无锁并发读与原子发布（`write_index`）**：写操作通过 `.import.lock`（`BEGIN IMMEDIATE`）串行化，先用 SQLite `.backup()` 克隆到 `.build-*` 临时目录构建，最后用 `os.replace()` 原子替换（带 Windows 读锁重试），在线检索始终以 `?mode=ro` 只读打开，绝不会读到半成品索引。

### 3.3 向量路：零重依赖本地 `.npz` 引擎 + 断点续建 + 熔断降级（`vectors.py`）
- **为什么不引入 Milvus / Qdrant / Chroma？**
  - 一本工业手册只有数千个段落，L2 归一化后的 `float32` 向量矩阵仅几 MB 到几十 MB。用 NumPy `np.einsum("ij,j->i", matrix, query_vec)` 做精确余弦相似度只需毫秒级，**零额外运维组件、零网络往返、和 `manuals.sqlite3` 同目录随用户私有/全局作用域隔离**！
- **指令感知非对称编码**：接入 `OllamaEmbedder`（默认 `qwen3-embedding:8b`），文档使用结构化模板 `Code / Title / Section / text`，查询使用英文指令前缀 `QUERY_TEMPLATE` 弥合中文查询与英文手册的跨语言语义差距。
- **完整性与可恢复性**：
  - `.npz` 文件禁用 pickle（`allow_pickle=False`），内含 `manifest` 校验 `corpus_sha256`、`matrix_sha256`、`model_digest` 和维度，防语料增删后向量错位；
  - 向量构建支持**按批次持久化断点续建**（`.vector-build.sqlite3`），中断后重跑跳过已完成批次，但若检测到语料或模型摘要变化则自动清零重建。
- **生产级熔断与降级（`_Circuit`）**：
  - 连续 `3` 次瞬态失败（`embedding_timeout` / `embedding_unavailable` / `embedding_http_error`）熔断开启 `60s`；到期放行**单次探活请求**并用代际号防止迟到的旧请求误关断路器；
  - 当 `fallback_to_rules=True` 时，向量服务宕机自动透明降级为纯规则检索（`rrf → hybrid_concepts`，`evidence_rrf → evidence_rules`），并在回执中如实标注 `fallback_reason`，**保证诊断主链路永不因 Embedding 服务故障而瘫痪**。

### 3.4 RRF 融合、条款级证据门控与多版次消歧（`tools.py`、`evidence.py`）
1. **RRF 倒数排名融合（`_rrf` / `_hybrid_rank`）**：
   $$\text{score}(p) = \sum_{r \in \{\text{rule}, \text{vector}\}} \frac{w_r}{k + \text{rank}_r(p)}, \quad k = 20$$
   - 常规 `rrf` 模式：`depth=12`、`rrf_k=20`、`vector_weight=1.5`、`rrf_min_similarity=0.75`，并设计了**规则领跑救援机制**——当所有向量分略低于 `0.75` 时，允许与规则 Top-3 重合且相似度 `≥ 0.70` 的候选进入融合，减少漏召回。
   - `evidence_rrf` 模式：`depth=20`、`rrf_k=20`、`vector_weight=1.0`，融合后的 Top-20 候选交给下一级条款门控精选。
2. **条款级证据门控（`evidence.py:select_evidence`）**——让 `hard_false_accept` 归零的秘密武器：
   - **60+ 口语工业术语映射（`_TERMS`）**：如“急刹”→`ramp-down`、“电压往上窜”→`overvoltage`、“少了相”→`phase failure`、“测温头”→`temperature sensor`、“飞车重启”→`flying restart`；
   - **10 类越界属性硬拒答（`_ATTRIBUTES`）**：识别价格/报价、寿命、序列号、现场历史事件（“昨天跳闸几次”）、保修、库存、理赔、密码、上门预约、IP 地址等手册外问题，除非原文里真有正则证据（如价格货币数字），否则一律判不合格返回 `no_results`；
   - **子句级精准裁切**：把长段落按项目符号和句子切分，要求满足段落类型（`cause`/`remedy`/`diagnostic_value`）、故障/报警前缀、精确参数号及至少 `min_anchors=2` 个语义锚点，惩罚空泛导语（`-12`），最终裁出 `≤280` 字符、自包含的逐字摘录（既省上下文 Token，又确保证据完整）。
3. **多版次与多索引隔离路由**：
   - `lookup_drive_code` 命中多个适用版次时返回 `ambiguous_version` 与最多 4 个候选引用，要求明确版次而非随机盲选；
   - Web 端 `manual_runtime.py` 根据用户权限组合 `(global_index, user_private_index)`，在两个独立索引各自排序后交替归并去重，天然保证用户私有手册绝不串给他人。

---

## 4. 盲测评估与架构取舍（真实数据）

项目没有凭感觉调参，而是冻结了 **v2 手册评测协议**（[questions_v2.json](../../tests/manual_eval/questions_v2.json)、[protocol_v2.json](../../tests/manual_eval/protocol_v2.json)、[blind_results_v2.json](../../tests/manual_eval/blind_results_v2.json)）：共 48 题（10 道开发题 + 38 道盲测题，盲测含 36 道搜索题：24 道可回答题 [其中 22 道中文无码口语题]、10 道困难负例、2 道适用范围题，以及 2 道精确查码题），正式对比时关闭降级。

| 实验组 | 策略说明 | `hit@1` | `hit@5` | `support@5`（摘录足以作答） | 困难负例误收（越低越好） | 搜索 P95 延迟 |
|---|---|---:|---:|---:|---:|---:|
| `default` | 仅 `hybrid_concepts` 规则检索 | 1/24 | 1/24 | 0/24 | 3/10 | 10.6 ms |
| **`fusion`** | **`evidence_rrf`（规则+`qwen3-embedding:8b` RRF + `select_evidence`）** | **9/24** | **16/24** | **9/24** | **0/10** | **1,221.5 ms** |
| `rerank` | `fusion` + `qwen3-reranker` 重排 | 14/24 | 16/24 | 9/24 | 0/10 | 11,317.8 ms |

### 面试官最爱听的 3 条数据洞察
1. **为什么中文无码问题必须上混合检索 + 证据门控？** `default` 规则路在未见过的中文口语题上 `hit@5` 只有 `1/24` 且误收 3 道困难负例；引入 `fusion` 后，向量路在 22 道中文无码题上实现了 **`zh_vector_hit@20 = 22/22`** 满召回，配合条款门控把困难负例误收压到 **`0/10`**，`hit@5` 飙升到 `16/24`。
2. **为什么区分 `hit@5`（16/24）和 `support@5`（9/24）？** `hit@5` 只看“正确段落有没有进前 5”，但大模型实际看到的是被截断/裁切后的 `ToolOutput.content` 摘录！`support@5` 严格要求返给模型的文字里包含完整核验子串。这说明 RAG 评测不能只看 Recall@K，还要测**真正进入模型上下文的证据充分性**。
3. **为什么实测了 Reranker 却没有默认开启？** 加 `qwen3-reranker` 后，`hit@1` 从 9/24 涨到了 14/24（首位更准），但大模型本来就会同时读前 4~5 条摘录——**`hit@5`（16/24）和 `support@5`（9/24）完全没涨，P95 延迟却从 1.22s 暴涨到 11.32s（+10 秒）**！对于多轮 Agent 工具调用来说，性价比极低，因此果断保留 `evidence_rrf` 作为默认主力。

---

## 5. v5.4 三级引用在线溯源与 PDF 异步建库

代码位置：[manual_service.py](../../backend/app/services/manual_service.py)、[manual_baseline.py](../../backend/app/services/manual_baseline.py)、[manual_jobs.py](../../backend/app/services/manual_jobs.py)、[PdfViewerPanel.tsx](../../frontend/src/components/PdfViewerPanel.tsx)。

### 5.1 解决的真实痛点（ADR-016）
实机使用中发现：Agent 回答给出了权威引用 `[A5E33839529 · P905]`，但点击却弹出空列表。排查根因发现：内置基线索引里的原件和用户自己上传的 PDF 是**比特级相同的文件（同一 SHA-256）**，只是用户上传时没自动识别文档号，手填成了 `g120 · 12/2026`，导致按 `document_number` 精确查询失配。

### 5.2 三级优先级引用解析（`GET /api/v1/manuals/resolve`）
既修好历史会话溯源，又死守私有手册权限隔离（绝不跨用户借用他人私有 PDF）：
1. **Tier 1（用户可见 DB 手册精确匹配）**：仅在 `visible(user)`（全局 + 本人私有）中忽略大小写匹配 `document_number`（+ 可选 `edition`），优先 `status="ready"`；
2. **Tier 2（基线 SHA-256 指纹桥接）**：若 Tier 1 未命中，查询内置基线索引找出权威文档号对应的 `sha256`，再回查 `visible(user)` 中同 `sha256` 的用户手册，返回“文件指纹匹配”及权威版次；
3. **Tier 3（内置基线原件受控兜底）**：若 DB 未上传，校验基线目录下直接子级 PDF（`path.is_relative_to(root)` 防符号链接逃逸 + 实时校验 SHA-256），返回受 JWT 鉴权的 `/api/v1/manuals/baseline/{sha256}/file`。

### 5.3 上传防呆、异步建库与 HTTP 206 按页加载
- **上传前自动探测（`POST /api/v1/manuals/inspect`）**：选中 PDF 后立刻流式算 SHA-256 并匹配基线指纹，未命中则读 PDF 元信息与前 5 页正则自动提取文档号、版次、设备系列、控制单元与固件版本预填表单，从源头避免手填出错。
- **异步建库与事务回滚安全（`manual_jobs.py`、`manual_storage.py`）**：
  - 自定义 `ManualUploadRoute` 在流式读取 multipart 阶段即拦截超 100MB 与非 `%PDF-` 魔数文件；文件名只作展示，落盘使用服务端 UUID 防路径穿越；
  - `POST /upload` 返回 `202 Accepted`，按作用域目录加 `asyncio.Lock` 串行执行 `pending → parsing → indexing → embedding → succeeded`；
  - 发布索引时备份旧文件 → 原子替换 → `await db.commit()`，并用 `asyncio.shield` 护住提交与失败回滚，避免 DB 提交失败或取消导致磁盘与库不一致。
- **鉴权 HTTP 206 Range 预览（`PdfViewerPanel.tsx`）**：
  - 942 页 PDF 超过 5MB，全量下载极慢。前端先用统一 `request()` 客户端发一个极小的 `Range: bytes=0-0` 探针（好处：**若 Access Token 刚过期，能无缝走全局单飞 Refresh 逻辑，避免 PDF.js 直接 401 报错**），随后 `pdfjs-dist` 配置 `disableAutoFetch: true, disableStream: true, rangeChunkSize: 65536` 携带 `Authorization` Header 按需 206 分片拉取第 905 页，毫秒级秒开！

---

## 6. 面试高频追问 Q&A

### Q1：你的混合检索怎么融合两路分数？为什么选 RRF 而不是加权分数相加？
**回答模板**：因为规则路的打分是无界离散得分（比如命中双语概念 `+4`、命中参数号 `+10`），而向量路是 `[0, 1]` 的余弦相似度，两者量纲和分布完全不同，直接线性加权对参数极其敏感。RRF（Reciprocal Rank Fusion）只依赖两路的**名次（rank）**，公式为 `weight / (k + rank)`（我们取 `k=20`），天然消除量纲差异，且让在两路都靠前的段落获得显著融合优势；同时我们在 RRF 之前设了向量相似度门槛（`0.75`，配合规则 Top-3 领跑救援降到 `0.70`），避免低相关噪音靠名次混进来。

### Q2：你们没有用专业向量数据库，如果以后手册数量扩展到上千本怎么办？
**回答模板**：这是基于当前数据规模的务实选型。单台或单产线变频器列表手册通常只有数千个故障段落，`.npz` + NumPy 点积在毫秒级完成精确检索，且天然和 SQLite 按 `global/`、`users/{id}/` 目录做多租户物理隔离，运维成本为零。如果未来扩展到百万级跨产线文档，只需保持 `VectorSearch` 抽象不变，把底层替换成带租户 `user_id/scope` metadata filter 的 Qdrant/Milvus/pgvector 即可，上层的 RRF 和条款级门控 `select_evidence` 逻辑可以完全复用。

### Q3：如果 Ollama 向量服务挂了或者超时了，用户还能查手册吗？
**回答模板**：完全可以。我们在 `VectorSearch` 里实现了状态机熔断器 `_Circuit`：连续 3 次超时或网络错误就熔断 60 秒，避免每个请求都傻等 10 秒超时；同时在 `fallback_to_rules=True` 时自动透明降级到规则检索（`evidence_rrf → evidence_rules`），并在回执里标记 `fallback_reason`。60 秒后放行单个探活请求，向量服务恢复后自动切回混合检索。

### Q4：怎么防止用户通过修改 PDF URL 偷看别人的私有手册或读取服务器任意文件？
**回答模板**：四道防线：第一，PDF 不走静态文件直出，全部经过 JWT 鉴权接口；第二，上传文件名只作展示，磁盘路径由服务端 UUID 生成，索引分 `global/` 和 `users/{id}/` 物理目录隔离；第三，下载和 `/manuals/resolve` 严格校验 `scope == 'global' OR owner_id == current_user.id`，基线原件下载还会检查 SHA-256 登记且通过 `path.is_relative_to(root)` 阻断符号链接路径逃逸；第四，响应头设置 `Cache-Control: private, no-store`，防止代理层缓存私有手册分片。

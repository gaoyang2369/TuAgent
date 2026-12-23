# 004 手册检索基准离线验收 · 2026-12-23

[进度与阻塞](../../progress/2026-12-23-004-retrieval-benchmark.md) · [原始复核](2026-12-23-002-retrieval-recount.md) · [计数协议](../../../tests/manual_eval/protocol_v2.json)

基线 `d28624b`，Linux，Python 3.12.9，独立 Worktree 与虚拟环境。仓库根目录执行 `export PYTHONPATH="$PWD/src:$PWD/tests"`。

## T01 历史重算

执行 `python tests/manual_eval/recount.py` 和 `python -m unittest test_manual_recount -v`。4 项通过。脚本比对题集摘要、逐题顺序、标签和汇总，按位置及完整子串重新检查每组摘录。候选与最终段落使用归档的全组命中标记和名次，原始记录没有完整的候选 ID，不能据此重建索引或独立证明标注正确。

| 归档组 | 查码通过 / 2 | 可答命中 / 24 | 可答支持 / 24 | 多证据支持 / 2 | 中文无代码向量候选→命中→支持 / 22 | 误收 / 10 | 搜索 P95 ms |
|---|---|---|---|---|---|---|---|
| default | 2 | 1 | 0 | 0 | —→1→0 | 3 | 10.573 |
| rules_items | 2 | 4 | 3 | 1 | —→2→1 | 0 | 21.839 |
| frozen_rrf | 2 | 3 | 0 | 0 | 22→3→0 | 1 | 1215.099 |
| fusion | 2 | 16 | 9 | 2 | 22→14→7 | 0 | 1221.521 |
| rerank（仅归档） | 2 | 16 | 9 | 2 | 22→14→7 | 0 | 11317.847 |

五组搜索均完成 36/36，含 24 可答、10 困难负例和 2 范围题。查码与预热单列。多证据 b03、x04 与其他切片重叠。fusion 的参数题 x03、对比题 x04 均支持。中文无代码题中 b01、b02、b11、b18、b22 返回空，b06、b15、b21 前五不全，b05、b07、b08、b09、b13、b16、b20 已命中但摘录不足，b03 等 7 题支持。default 误收 n02、n03、n06，frozen_rrf 误收 n06。各组完整题号由脚本输出。

section12 的 original 和 candidate 均有 4 道可答、3 道困难负例。两次 fusion 均预热失败，逐题均为 embedding_unavailable，完成 0/7，质量不可评价。rules_items 均完成 7/7，可答支持分别 0/4、2/4。不能跨环境或用固定候选回放替代向量实测。

## T02、T03 运行格式与故障注入

旧协议、题集、冻结快照和逐题结果保留。入口 [evaluate_v2.py](../../../tests/manual_eval/evaluate_v2.py) 输出独立的 `retrieval-v3`，只接收公开题。每次使用新的输出路径，先准备获准的独立只读副本。向量组仅在已授权并显式设置 `OLLAMA_BASE_URL` 的终端中运行，模型取协议值，设置了 `EMBEDDING_MODEL` 时必须匹配。预热与每次查询均核对服务摘要。勿沿用历史文件中的地址。

```bash
export PYTHONPATH="$PWD/src:$PWD/tests"
mkdir -p build
python tests/manual_eval/evaluate_v2.py --split dev --arms default rules_items \
  --pdf "$PDF" --index-dir "$INDEX" --out build/dev-rules.json
python tests/manual_eval/evaluate_v2.py --split public-v2 --arms default rules_items frozen_rrf fusion \
  --pdf "$PDF" --index-dir "$INDEX" --out build/public-four.json
```

`--split section12` 也可运行，旧别名 `new` 统一记作 section12。仅指定 `--arms frozen_rrf fusion` 可单跑向量组。指定 `--case b01 b06 b07 b03` 只用于排查，禁用全量门槛。退出码 0 表示所选组完整运行，1 表示有组不可比，2 表示参数或输出冲突。质量通过数需另看报告。

| 组 | 请求模式与参数 | 合成夹具 | 本轮真实状态 |
|---|---|---|---|
| default | hybrid_concepts，规则 | 通过 | 缺 PDF 和 SQLite |
| rules_items | evidence_rules，深度 20，min_anchors 2 | 通过 | 同上 |
| frozen_rrf | rrf，融合深度 12，k=20，向量权重 1.5，阈值 0.70、0.75 | 通过 | 另缺匹配矩阵和获准服务 |
| fusion | evidence_rrf，深度 20，k=20，向量权重 1，min_anchors 2 | 通过 | 同上 |

**006 对接**　运行号、UTC、Git 和代码摘要、样本摘要、划分、题序、期望与实测资产在顶层。每组保留 settings、vector_assets、live_digest、warmup、errors、comparable、summary、cases。每题有题次、execution、quality、reason、耗时，实际调用含请求模式、实际模式、降级原因、HTTP 次数和耗时。查码及部分范围拒答先于排序。生成、会话、提示词、上下文、回答与归档引用不适用，用量、费用和服务端硬件未知。无服务地址、问题与摘录正文。正式组禁用降级，均顺序执行、预热 1 次。向量每请求超时 10 秒，默认 24 线程，无查询向量缓存，摘要 TTL 为 0，熔断 3 次 / 60 秒。历史请求数和缓存策略可能不同，耗时不直接相减。

**007 对接**　expected_ids 按组列出可接受 ID。candidate_ids 保留各路按代码分组的顺序，每路每组取前 20，再算并集。visible_ids 取前五，查码另存引用。groups 内 hit、support 分别为首个同范围段落和完整摘录名次，取所有组最晚名次，缺一组即未覆盖。看 decisions、逐题原因和 paired_vs_default 定位变化。summary 按计划、尝试、完成、可评分和通过分母给出两种通过率，困难负例误收也分别除以尝试和完成数。零分母为 null。P50/P95 使用全部尝试搜索的最近秩，含超时，排除预热和查码。单次实验只变检索组。任一前置、预热或执行错误使该组不可比，保留失败时延和未运行题。旧协议的 95% 完成、P95 ≤ 2500 ms、误收 ≤ 1 且不高于 default、中文支持净增 ≥ 3 仅供完整 public-v2 对照，不能用于决定新题门槛。

执行 `python -m unittest test_manual_benchmark -v` 所覆盖的 9 项用例随全量 199 项通过。利用合成 SQLite、临时矩阵和 FakeEmbedder 走实际 SDK。校验 PDF、语料、单个替代证据、矩阵摘要、ID 顺序、模型漂移、服务中断、查询超时、降级、缺路、混合组隔离、配对和防覆盖。缺资产时用默认路径实测 dev 两规则组，均为 pdf_missing、index_missing，计划 10、尝试 0，退出 1。四组预检另报 embedding_not_configured，未调用真实服务。

## T04 划分与复核范围

执行 `python tests/manual_eval/audit_splits.py`。在本机追加 `--draft .manual/holdout-v3-draft-1/questions.json` 只打印候选分布与摘要。获准副本到位后追加 `--pdf "$PDF"`，先校验文件摘要，再按 PDF 物理页逐项匹配原文，缺失项按题号、组、替代项、页码定位。文本提取失败须回看页面。索引内的代码、类型、页码、证据子串及 ID 由运行入口另验。

| 用途 | 数量 | 题型 | 必需组 / 可接受项 | 规范化输入摘要前 12 位 |
|---|---:|---|---|---|
| dev 开发 | 10 | 中文无代码 4，英文 2，困难负例 3，范围 1 | 6 / 6 | 08a8eb001603 |
| public-v2 公开回归 | 38 | 中文无代码 22，参数和对比各 1，困难负例 10，范围和查码各 2 | 28 / 28 | 42f1d597701c |
| section12 公开回归 | 7 | 中文无代码 4，困难负例 3 | 4 / 4 | 8c33dec1e6d2 |
| regression 旧版公开回归 | 54 | 中文无代码与英文各 13，困难负例 9，范围 5，查码 4，未知码、中文带码、混合、参数各 2，对比与其他带码各 1 | 38 / 39 | ba934cd314c8 |

脚本逐题输出完整摘要和各组替代数。109 条记录来自同一手册版本，不能直接合并为独立样本。按规范化问法、同组、相同文件与代码/类型/页码、同一子串及本轮语义排查列出 49 对线索，其中 13 对跨划分。位置重合只触发复核，例如 D10 与 d206 询问不同检查项。J1/b05、J2/b20、J3/D01/D02/R01、J4/H11 的答案条款重叠。J5 与 H24/R03 同属报价，J6 与 n03 同属库存，J7 与 D17 同属现场发生次数。保留历史分母，禁止将这些问法移入留出。

**标注检查**　76 组共 77 个可接受项通过结构检查。b03 两个动作均需支持，x04 与 H06 要求两码分别覆盖，R02 同组两种证据任选其一。拒答分为现场或商业信息无依据、未知代码、版次或系列不匹配、章节不符、代码冲突和查码无条目，按原状态且不得误收。d207、d209 已有问号替换，保留尝试并标 review，不计入可评分数。以上是自动检查及题意排查。本次没有原 PDF、独立标注人或新版本依据，页码、替代证据是否充分及拒答理由尚未完成人工签核。

**新留出草案**　`holdout-v3-draft-1` 本地 12 道，中文口语 3、多证据 2、相似码 2、跨页 1、无答案 2、跨版本 2。按主要考点计数，具体条款和题型仍待核实。题面规范化 SHA-256 为 `5c4e96b50b6fc96196f88457d446c801cab20893cbb3b72ce869f4894f48c583`，仅用于辨识草案。题号、同组和规范化问法初筛无冲突。私有题面与空白复核表分开存放，未入库，未执行检索，未冻结。独立复核时先核授权和适用范围，再按同义意图、相邻条款、版本族排重。按组保存可接受的代码、类型、物理页与原文，无答案记录原因。全组命中和可见支持分开计分，跨页需覆盖指定各页，拒答需匹配范围与状态。未核实的题不得转正。经独立复核后另定门槛，冻结题面、答案、语料与模型摘要并重跑对照。

## T05 口径与最终验收

校准[检索与引用](../../interview-guide/2026-12-08-002-hybrid-retrieval-and-citation.md)和[简历与面试](../../interview-guide/2026-12-08-006-resume-and-interview.md)。逐行核对五组 hit@1、hit@5、support@5、困难负例误收和 P95，修正 default 首位命中为 0/24。SDK 默认 hybrid_concepts，Web 同时配置服务和模型时选 rrf 并允许降级，正式实验的 fusion 不代表线上默认。四组真实可比性见上表，本次不支持更改默认值。

| 验证 | 结果 |
|---|---|
| `python -m unittest test_manual_recount test_manual_benchmark test_manual_splits -v` | 17 项通过 |
| `python -m unittest discover -s tests -v` | 203 项通过，无跳过 |
| `ruff check .` | 按[历史根目录环境](../web-platform/phase-5/2026-12-01-005-phase-5-final-acceptance.md)使用 Ruff 0.15.21，全仓通过 |
| Ruff 0.17.8 | 首次全仓检查在既有代码报告 146 项，另对本次 8 个 Python 文件检查全部通过，未改无关文件 |
| 重复执行 recount、审计草案、检查命名、计划配对、本地链接和 `git diff --cached --check` | 重算输出逐字节相同，草案与复核表摘要一致，文档检查通过 |
| `git diff --exit-code d28624b -- src backend frontend 'tests/manual_eval/*.json'` | 无差异 |

复跑需 [v2 题集](../../../tests/manual_eval/questions_v2.json)对应的 A5E33839529 英文 02/2023 版、独立索引目录中的 manuals.sqlite3（1,380 条可检索段落），向量组另需 manual-vectors.npz、获准的 Ollama 地址和 qwen3-embedding:8b。PDF、语料、矩阵和模型应与本报告顶部链接的协议摘要一致。跨版验证另需获准的版次依据。未读取部署环境、访问默认内网地址或调用真实模型。

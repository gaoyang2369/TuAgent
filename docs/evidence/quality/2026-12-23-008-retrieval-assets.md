# 004 第二轮审查与真实资产复跑 · 2026-12-23

[专项进度](../../progress/2026-12-23-004-retrieval-benchmark.md) · [首轮离线记录](2026-12-23-003-retrieval-benchmark.md) · [冻结协议](../../../tests/manual_eval/protocol_v2.json)

在 `ca13aa9` 的干净 Worktree 上运行，Linux、Python 3.12.9。两组规则完成四个公开划分，public-v2 的 76 条题目与策略组合均复现历史状态、命中名次、支持名次和误收标志。两组向量未运行。未变更 SDK、Web 路由、部署配置、历史数据或冻结协议。

## 第二轮整改

[评分器](../../../tests/manual_eval/benchmark_metrics.py) 版本 `all-groups-v3.1`。困难负例保留全体误收数及尝试、完成两个分母。新增 `review`、`false_accept_scorable` 和 `false_per_scorable`。新率的分子和分母仅取已完成且质量为 pass 或 fail 的样本。零分母返回 null。dev 两组均尝试且完成 3 道困难负例，d207、d209 题面损坏，各计 1 道待复核。两组原口径均为 0/3，可评分口径均为 0/1。

评分前逐条检查搜索输出。最多 5 条，每条最多 24 个按空白切分的词、280 个字符。SDK 在截取后附加的首尾 `…` 各扣除至多一个，内部省略号、重复标记和原文空白仍占字符。超限沿用 invalid_output，该题不计成绩且该组不可比。查码返回标题，单列核对。

## 独立资产与真实原文

使用仓库外的 `TuAgent-assets/manual-eval/`。源件仅读取，复制前后及评测结束后摘要一致。独立副本只读，未重建 SQLite 或矩阵。留出题面和复核表各一份原样副本，另存候选核对记录。五份副本均不在 Git 内。

| 文件 | 文件 SHA-256 |
|---|---|
| pdf/g120-cu240be-2-0223-en.pdf | `d6a1e4b9728de4d577b00dd5a81af761c7f57809afbe2557791d3870054912af` |
| index/manuals.sqlite3 | `c8f0eb50e64341560c5c2147841cae53a0f51df57324d0ffe9d4c8c323bf4fc1` |
| index/manual-vectors.npz | `355adf34b1560e957d82d0c80d2ff0469fd6801ecf01276d79725be022d84a0b` |
| holdout/holdout-v3-draft-1/questions.json | `4c2d9beb2024cdba6e84ca6420b696e4c654e44f1767438e2f433b5d0d0eae09` |
| holdout/holdout-v3-draft-1/review.json | `f319e56c964089d537cce3198c93469d7f57c5126d0af52d94dde4cbb4e62dc5` |

PDF 为 942 页，物理第 3 页及索引元数据确认 A5E33839529、英文 02/2023、CU240E-2、4.7 SP14。SQLite 只读完整性检查为 ok。按 SDK 重算 1,380 个唯一可检索 ID，语料摘要为 `3f37d793f726b4d229dc362a0f340dd2853ab3d16184a828bfd4e5e2a52a79b3`。四个划分的 109 条记录中有 76 个必需组，共 77 个候选项，覆盖 26 个物理页。逐项在指定页提取文本中匹配 77/77，按代码、类型、页码、原文定位到索引 77/77。文本匹配仅做大小写和空白归一，人工语义签核另计。

矩阵载入时关闭 pickle。核对模板、段落 ID 顺序、模型名和摘要，矩阵为 1,380 × 4,096 的 float32，数值全部有限，行范数在 0.99999994 至 1.0 之间。重算矩阵本体摘要为 `48765a3db2a941669664efe00a54a28b5ea04b4c3dc1de38cb37999d78fadbed`，与协议一致。矩阵记录的 qwen3-embedding:8b 摘要为 `64b933495768fbd3b87c20583d379728a07471e0c66733a9df87cd1901b3c44b`，与协议一致。NPZ 文件摘要与矩阵本体摘要分别核对。

## 真实规则结果

每组每划分预热 1 次，固定题序，逐题 1 次。两组各 109/109 完成，其中搜索 103/103、精确查码 6/6，107 道可评分，2 道待复核。规则组没有模型 HTTP 请求，无超时、降级或超限。P50 和 P95 取全部尝试搜索的最近秩，排除预热与查码。时间只代表本次机器和负载。下表的候选、命中、支持分母为本行可答搜索数，三列均要求覆盖全部必需组。误收分母为可评分困难负例数。

| 划分 | 策略 | 完成 / 计划 | 可答 | 候选前 20 | 前五命中 | 摘录支持 | 误收 | P50 / P95 毫秒 |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| dev | default | 10/10 | 6 | 2 | 2 | 2 | 0/1 | 2.587 / 48.566 |
| dev | rules_items | 10/10 | 6 | 2 | 2 | 1 | 0/1 | 2.892 / 48.404 |
| public-v2 | default | 38/38 | 24 | 5 | 1 | 0 | 3/10 | 2.584 / 7.976 |
| public-v2 | rules_items | 38/38 | 24 | 7 | 4 | 3 | 0/10 | 2.670 / 8.527 |
| regression | default | 54/54 | 34 | 24 | 21 | 17 | 6/9 | 3.641 / 49.135 |
| regression | rules_items | 54/54 | 34 | 27 | 21 | 19 | 0/9 | 4.098 / 53.249 |
| section12 | default | 7/7 | 4 | 2 | 1 | 1 | 3/3 | 5.751 / 10.729 |
| section12 | rules_items | 7/7 | 4 | 2 | 0 | 0 | 0/3 | 5.812 / 9.741 |

public-v2 的 default 命中 b08，摘录不足，误收 n02、n03、n06。rules_items 命中 b08、b19、x03、x04，除 b08 外均支持。中文无代码 22 题的候选、前五命中、摘录支持分别为 5→1→0 和 5→2→1，净增 1，未达到旧协议要求的净增 3。其他划分存在由通过转为失败的题。d203 摘录不足，H05、J3 错误拒答，H04-en 前五证据不全。section12 的 rules_items 与历史 original 的逐题状态、支持名次、误收一致。未应用历史 candidate 补丁。各划分有重复意图，不将 109 条合并报告为独立样本的质量分数。

### 复现与逐题文件

在本 Worktree 的独立虚拟环境执行。报告位于忽略目录 `build/round2/`，逐题含请求次数、候选与最终 ID、各组命中及支持名次、耗时和失分原因。以下复验使用新的目录，保留本轮输出。

```bash
set -e
export PYTHONPATH="$PWD/src:$PWD/tests"
assets="$PWD/../TuAgent-assets/manual-eval"
pdf="$assets/pdf/g120-cu240be-2-0223-en.pdf"
mkdir -p build
out=$(mktemp -d build/manual-check.XXXXXX)
python tests/manual_eval/audit_splits.py --pdf "$pdf" \
  --draft "$assets/holdout/holdout-v3-draft-1/questions.json" > "$out/pdf-audit.json"
for split in dev public-v2 regression section12; do
  python tests/manual_eval/evaluate_v2.py --split "$split" --arms default rules_items \
    --pdf "$pdf" --index-dir "$assets/index" --out "$out/$split-rules.json"
done
```

| 本轮文件 | 运行号 |
|---|---|
| dev-rules.json | `266080c06c8342eda0bfd5c151b5178c` |
| public-v2-rules.json | `0717f6d2111440238de9837c85f52a32` |
| regression-rules.json | `811205cb2f204799a86837c56ee03a9e` |
| section12-rules.json | `9a20d64aa1354d939e5ebb601e841509` |

## 向量服务与留出边界

上海时间 14:42:10，使用本轮授权终端配置，GET /api/tags 与合成短句 POST /api/embed 各一次，均在连接阶段返回 `[Errno 111] Connection refused`。SDK 对后者报告 embedding_unavailable。无法确定在线模型是否存在、摘要是否匹配、短句向量是否为 4,096 维且数值有效。frozen_rrf、fusion 均未启动，完成率、质量和时延不适用。未用规则降级或旧成绩填补。服务恢复后先核对在线摘要及短句维度、有限值和非零范数，再按[首轮命令](2026-12-23-003-retrieval-benchmark.md)重新同批运行四组。

留出草案未参与任何检索实验、调参或冻结。只按原文和静态条目核对，12 道均待独立复核。2 道有直接候选，2 道存在问法歧义，4 道超出当前条款范围或有前提冲突，2 道拟拒答，2 道缺旧版或固件适用材料。11 个索引候选片段和 13 处辅助原文在指定物理页核对，辅助原文仅供复核。证据、问题和复核记录均保留在本地，未将其作为正式答案。

## 验证与合入范围

- `python -m unittest test_manual_benchmark test_manual_splits test_manual_recount -v` 通过 20 项，含待复核误收隔离、零分母、边界截断和超长摘录失去可比性。
- `python -m unittest discover -s tests -v` 通过 206 项，无跳过。Ruff 0.15.21 的 `ruff check .` 与 Ruff 0.17.8 的本轮 3 个 Python 文件检查均通过。
- 对照 d28624b，SDK、前后端、部署目录及手册评测 JSON 无差异。核对了文档命名、计划配对、链接和 `git diff --cached --check`。

评测器整改和规则复现具备本地合入依据。合入前核对并行分支共用的两个索引及证据编号。未验证正式向量效果和新题集质量，无依据更改默认检索策略。

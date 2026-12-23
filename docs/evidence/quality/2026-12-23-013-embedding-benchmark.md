# 006 冻结四组对照 · 2026-12-23

[专项进度](../../progress/2026-12-23-006-embedding-runtime.md) · [004 资产与规则对照](2026-12-23-008-retrieval-assets.md) · [冻结协议](../../../tests/manual_eval/protocol_v2.json)

**16 个划分与策略组合全部可比**。四组各完成 109/109，其中搜索 103/103、精确查码 6/6。按原题目顺序逐题配对，零执行错误、超时、隐式降级和输出超限。每组可评分 107 条。dev 的 d207、d209 题面损坏，四组均保留 review。划分有重复意图，不合并为独立样本质量分。向量组每组 94 次搜索实际调用模型，另 9 次搜索在作用域或代码检查处提前返回，6 次查码未执行向量排序。

## 可比条件与交接

在干净的公共基线 `78e6b3a` 使用 retrieval-v3、all-groups-v3.1 和 g120-evidence-v2。Linux x86_64、i9-13900K、32 逻辑 CPU、Python 3.12.9。服务端硬件和价格未知。仅检索，无生成、提示词、采样参数、上下文预算、回答或归档引用。唯一变量为检索策略。复跑前后 PDF、SQLite 和 NPZ 文件摘要均与 004 一致，始终与 006 新建索引分开，未读留出草案。初次执行在 regression 写完前中断，该目录整批排除。以下文件来自全新目录 `build/four.aWtI4i/`，仅保留本地。

| 核验项 | SHA-256 |
| --- | --- |
| 协议 | `1d83b55c469965b1f5d73cfc9a8bb5256156a60025a448b644b086df711df53c` |
| questions_v2.json（LF） | `3d453808b0a32be2dc32712a049aaa1b0f3a7bbcd7d1d9e8b1f6df43cd4da453` |
| SDK manual | `e5c9b398c073818617ab7c28752ba3174d65dcd5eea240b12186eb42f1d26153` |
| 评分文件集合 | `0b31bd989aac7968aac1aaae2463d6b600eb359352020c51a84e64291a5afb27` |
| PDF | `d6a1e4b9728de4d577b00dd5a81af761c7f57809afbe2557791d3870054912af` |
| SQLite | `c8f0eb50e64341560c5c2147841cae53a0f51df57324d0ffe9d4c8c323bf4fc1` |
| 语料 | `3f37d793f726b4d229dc362a0f340dd2853ab3d16184a828bfd4e5e2a52a79b3` |
| NPZ | `355adf34b1560e957d82d0c80d2ff0469fd6801ecf01276d79725be022d84a0b` |
| 矩阵 1,380 × 4,096 | `48765a3db2a941669664efe00a54a28b5ea04b4c3dc1de38cb37999d78fadbed` |
| qwen3-embedding:8b 在线及冻结摘要 | `64b933495768fbd3b87c20583d379728a07471e0c66733a9df87cd1901b3c44b` |

| 文件 | 开始时间 UTC | 运行号 | 划分摘要 |
| --- | --- | --- | --- |
| public-v2.json | 07:45:05 | e0e4bc3743ac4bf49399d57fac080fdb | `42f1d597701c87ecc6b62ab211743f6fe2a34896d65fb4154279d79d86d42f61` |
| dev.json | 07:46:18 | c879bbbce8b74d38930260e4fc95c1b4 | `08a8eb001603d08281e939df2e6fe2b5799c3024e4bfeda64b0e2d6ee6496c79` |
| regression.json | 07:46:37 | 16fca83f66a64e2caf8bbd66f7ea04ba | `ba934cd314c842279e509484c61e4362167e74be2528709244750e2748e45930` |
| section12.json | 07:48:13 | 416445765e2148cd935b70ae5974f859 | `8c33dec1e6d2c4198062a47a8748cb3765d1af795ea6f0929992a68e75245946` |

按[指南](../../architecture/2026-12-23-003-batch-b-worktrees.md)核验在线模型与合成短句后，运行以下命令。每组预热一次、逐题一次，顺序固定，只保留组内 SDK 索引缓存。模型请求超时 10 秒、24 线程、摘要 TTL 为零、熔断阈值 3、恢复窗口 60 秒，无查询缓存。两向量组各预热 4 次，连同正式题各发 98 次 tags 和 98 次 embed。规则组无请求。

```bash
export PYTHONPATH="$PWD/src:$PWD/tests"
assets="$PWD/../TuAgent-assets/manual-eval"
out=$(mktemp -d build/four.XXXXXX)
for split in public-v2 dev regression section12; do
  python tests/manual_eval/evaluate_v2.py --split "$split" \
    --arms default rules_items frozen_rrf fusion \
    --pdf "$assets/pdf/g120-cu240be-2-0223-en.pdf" --index-dir "$assets/index" \
    --out "$out/$split.json"
done
```

## 质量与性能

default、rules_items、frozen_rrf、fusion 分别为 hybrid_concepts、evidence_rules、rrf、evidence_rrf。frozen_rrf 的融合深度 12、向量权重 1.5，fusion 深度 20、向量权重 1，均取 k=20。参数见[评测器](../../../tests/manual_eval/evaluate_v2.py)。候选预算 20，最多 5 条可见摘录，每条最多 24 词、280 字符。可答搜索的候选并集、前五命中和摘录支持均要求覆盖全部必需组。查码在 public-v2 各 2/2、regression 各 4/4 正确。

计划、尝试、完成三者相同，因此两种通过率相同。误收按可评分困难负例计算，dev 按尝试和完成口径均为 0/3。P50 与 P95 为全部尝试搜索的最近秩，排除预热和精确查码。请求栏为正式题的 embed 次数，tags 次数相同。

| 划分 | 策略 | 完成/计划 | 可评分 | 通过数（通过率） | 候选/命中/支持（可答数） | 中文无代码支持 | 误收 | 请求 | P50 / P95 ms |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| public-v2 | default | 38/38 | 38 | 11（28.9%） | 5/1/0（24） | 0/22 | 3/10 | 0 | 2.624 / 7.987 |
| public-v2 | rules_items | 38/38 | 38 | 17（44.7%） | 7/4/3（24） | 1/22 | 0/10 | 0 | 2.660 / 8.748 |
| public-v2 | frozen_rrf | 38/38 | 38 | 13（34.2%） | 23/3/0（24） | 0/22 | 1/10 | 34 | 982.431 / 1090.173 |
| public-v2 | fusion | 38/38 | 38 | 23（60.5%） | 24/16/9（24） | 7/22 | 0/10 | 34 | 975.159 / 1093.753 |
| dev | default | 10/10 | 8 | 4（40.0%） | 2/2/2（6） | 0/4 | 0/1 | 0 | 2.686 / 48.541 |
| dev | rules_items | 10/10 | 8 | 3（30.0%） | 2/2/1（6） | 0/4 | 0/1 | 0 | 2.718 / 47.680 |
| dev | frozen_rrf | 10/10 | 8 | 4（40.0%） | 6/2/2（6） | 0/4 | 0/1 | 9 | 932.458 / 1031.154 |
| dev | fusion | 10/10 | 8 | 5（50.0%） | 6/5/3（6） | 2/4 | 0/1 | 9 | 924.316 / 1046.982 |
| regression | default | 54/54 | 54 | 31（57.4%） | 24/21/17（34） | 2/13 | 6/9 | 0 | 3.848 / 48.957 |
| regression | rules_items | 54/54 | 54 | 39（72.2%） | 27/21/19（34） | 2/13 | 0/9 | 0 | 4.037 / 52.194 |
| regression | frozen_rrf | 54/54 | 54 | 27（50.0%） | 34/12/8（34） | 0/13 | 1/9 | 44 | 1036.670 / 1205.127 |
| regression | fusion | 54/54 | 54 | 43（79.6%） | 34/29/23（34） | 6/13 | 0/9 | 44 | 1051.206 / 1208.033 |
| section12 | default | 7/7 | 7 | 1（14.3%） | 2/1/1（4） | 1/4 | 3/3 | 0 | 6.105 / 10.815 |
| section12 | rules_items | 7/7 | 7 | 3（42.9%） | 2/0/0（4） | 0/4 | 0/3 | 0 | 5.709 / 9.564 |
| section12 | frozen_rrf | 7/7 | 7 | 3（42.9%） | 4/0/0（4） | 0/4 | 0/3 | 7 | 1012.974 / 4175.199 |
| section12 | fusion | 7/7 | 7 | 4（57.1%） | 4/3/1（4） | 1/4 | 0/3 | 7 | 1022.162 / 1053.708 |

**public-v2 上仅 fusion 同时达到旧门槛**。与 default 相比，中文无代码摘录支持净增 7，误收 3→0，搜索完成 36/36，P95 为 1,093.753 ms。rules_items 增 1、frozen_rrf 增 0。后者对应已配置 Web 的单索引模式，前五命中 3 题但可见摘录均不足。fusion 仍有 15 道可答题失败，且首条错码 6 次、错页 1 次。regression 的 frozen_rrf 支持数从默认的 17 降至 8。section12 的 frozen_rrf 在 J5 耗时 4,175.199 ms，其中 embed 占 4,164.422 ms，超过旧 P95 上限但未超时。各划分分开解释，不切换默认值。

### 失分拆分

拒答、证据不全、摘录不足、误收分别对应 false_refusal、incomplete_top5、insufficient_excerpt、false_accept。错码和错页按首条与前五分别计题，可能重叠。

| 划分 | 策略 | 拒答/不全/不足/误收 | 首条错码/错页 | 前五错码/错页 |
| --- | --- | --- | --- | --- |
| public-v2 | default | 17/6/1/3 | 5/0 | 6/0 |
| public-v2 | rules_items | 16/4/1/0 | 5/0 | 7/0 |
| public-v2 | frozen_rrf | 19/2/3/1 | 0/0 | 0/0 |
| public-v2 | fusion | 5/3/7/0 | 6/1 | 17/1 |
| dev | default | 4/0/0/0 | 0/0 | 2/0 |
| dev | rules_items | 4/0/1/0 | 0/0 | 2/0 |
| dev | frozen_rrf | 4/0/0/0 | 0/0 | 2/0 |
| dev | fusion | 0/1/2/0 | 1/0 | 5/0 |
| regression | default | 9/4/4/6 | 10/0 | 21/2 |
| regression | rules_items | 9/4/2/0 | 9/0 | 17/0 |
| regression | frozen_rrf | 22/0/4/1 | 1/0 | 8/0 |
| regression | fusion | 4/1/6/0 | 6/0 | 21/0 |
| section12 | default | 2/1/0/3 | 1/0 | 2/1 |
| section12 | rules_items | 3/1/0/0 | 1/0 | 1/0 |
| section12 | frozen_rrf | 4/0/0/0 | 0/0 | 0/0 |
| section12 | fusion | 1/0/2/0 | 0/1 | 3/1 |

### 相对 default 的题号配对

按第 1 次运行配对。无法比较只涉及待复核题。逐题候选、可见 ID、支持名次、请求与耗时见对应本地 JSON 的 `arms.<策略>.cases`。

#### public-v2

- **rules_items**　由错转对 b19、n02、n03、n06、x03、x04。无退步。均错 b01、b02、b03、b04、b05、b06、b07、b08、b09、b10、b11、b12、b13、b14、b15、b16、b17、b18、b20、b21、b22。无待复核题。
- **frozen_rrf**　由错转对 n02、n03。无退步。均错 b01、b02、b03、b04、b05、b06、b07、b08、b09、b10、b11、b12、b13、b14、b15、b16、b17、b18、b19、b20、b21、b22、n06、x03、x04。无待复核题。
- **fusion**　由错转对 b03、b04、b10、b12、b14、b17、b19、n02、n03、n06、x03、x04。无退步。均错 b01、b02、b05、b06、b07、b08、b09、b11、b13、b15、b16、b18、b20、b21、b22。无待复核题。

#### dev

- **rules_items**　无新增通过。由对转错 d203。均错 d201、d202、d204、d205。无法比较 d207、d209。
- **frozen_rrf**　无新增通过。无退步。均错 d201、d202、d204、d205。无法比较 d207、d209。
- **fusion**　由错转对 d202、d204。由对转错 d203。均错 d201、d205。无法比较 d207、d209。

#### regression

- **rules_items**　由错转对 D02、D06、D12、H11、H14、H17、H24、R01、R02、R03。由对转错 H05、H04-en。均错 D10、D11、D16、H01、H03、H04、H07、H08、H09、H10、H25、H01-en、H08-en。无待复核题。
- **frozen_rrf**　由错转对 D06、D12、H14、H17、H24、H08-en。由对转错 D01、H02、H05、H03-en、H04-en、H05-en、H07-en、H09-en、H10-en、H25-en。均错 D02、D10、D11、D16、H01、H03、H04、H07、H08、H09、H10、H11、H25、H01-en、R01、R02、R03。无待复核题。
- **fusion**　由错转对 D02、D06、D12、H04、H07、H09、H10、H11、H14、H17、H24、R01、R02、R03。由对转错 H05、H04-en。均错 D10、D11、D16、H01、H03、H08、H25、H01-en、H08-en。无待复核题。

#### section12

- **rules_items**　由错转对 J5、J6、J7。由对转错 J3。均错 J1、J2、J4。无待复核题。
- **frozen_rrf**　由错转对 J5、J6、J7。由对转错 J3。均错 J1、J2、J4。无待复核题。
- **fusion**　由错转对 J4、J5、J6、J7。由对转错 J3。均错 J1、J2。无待复核题。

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

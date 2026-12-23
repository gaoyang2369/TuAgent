# 历史手册 v2 逐题复核 · 2026-12-23

[质量评审](../../intent/2026-12-23-001-quality-review.md) · [004 评测交接](../../progress/2026-12-23-004-retrieval-benchmark.md)

源文件 `tests/manual_eval/blind_results_v2.json`，Git `67bd91b`。本次只重算已保存的实验记录，未请求服务，也未复查原 PDF 的标签正确性。

## fusion 的中文无代码题

下列四组全部在原始向量候选前 20 中命中。括号内为必需证据组全部命中时的最终名次。

| 结果 | 题数 | 题号 | 优先复核 |
|---|---:|---|---|
| 返回空结果 | 5 | b01、b02、b11、b18、b22 | 拒绝条件、范围和过滤日志 |
| 返回内容但前五不完整 | 3 | b06、b15、b21 | 融合、筛选与去重前后顺序 |
| 前五命中但可见摘录不足 | 7 | b05(5)、b07(1)、b08(1)、b09(1)、b13(1)、b16(1)、b20(2) | 原文和最终可见内容逐项对照 |
| 摘录充分 | 7 | b03(1)、b04(1)、b10(2)、b12(1)、b14(2)、b17(3)、b19(1) | 正例保护，确认改动后未退化 |

有 5 道题在第一位就命中，但摘录仍不足。先保持次序不动，只调取句范围，能直接验证这类损失是否可以减少。空结果与排序失败仍需逐题追踪，不能从上表断定根因。

## 复核步骤

在仓库根目录执行以下只读脚本。24 道可答由 22 道中文无代码、1 道参数、1 道对比组成。搜索 P95 另含 10 道困难负例和 2 道范围题。精确查码 2 道独立计算。

```bash
python3 -B - <<'PY'
import json, math
from pathlib import Path

data = json.loads(Path("tests/manual_eval/blind_results_v2.json").read_text(encoding="utf-8"))
for arm in ("default", "frozen_rrf", "rules_items", "fusion", "rerank"):
    pairs = [(c["slice"], c["arms"][arm]) for c in data["cases"] if c["slice"] != "lookup"]
    rows = [r for s, r in pairs if s in ("zh_no_code", "parameter", "compare")]
    hard = [r for s, r in pairs if s == "hard_negative"]
    times = sorted(r["ms"] for _, r in pairs)
    result = {
        "hit5": sum((r["retrieval_rank"] or 999) <= 5 for r in rows),
        "support5": sum((r["support_rank"] or 999) <= 5 for r in rows),
        "hard_false_accept": sum(r["false_hit"] for r in hard),
        "p95_ms": times[math.ceil(.95 * len(times)) - 1],
    }
    assert (len(rows), len(hard), len(times)) == (24, 10, 36)
    assert all(data["arms"][arm][k] == v for k, v in result.items())
    print(arm, result)
for c in data["cases"]:
    if c["slice"] == "zh_no_code":
        r = c["arms"]["fusion"]
        assert r["candidate_hit20"]["vector"]
        print(c["id"], r["status"], r["retrieval_rank"], r["support_rank"])
PY
```

五组四项均与原汇总一致。完整比较表见[质量评审](../../intent/2026-12-23-001-quality-review.md)。该复核不能替代 004 的基准重建或 007 的改动验收。

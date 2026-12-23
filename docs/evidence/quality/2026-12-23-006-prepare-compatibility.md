# 003 · T06 重写 prepare() 的兼容性复验

[专项进度](../../progress/2026-12-23-003-context-projection.md) · [上轮投影验收](2026-12-23-005-context-projection.md)

2026-12-23，分支 `fix/2026-12-23-003-context-projection`，基线 `27dc522`，Python 3.12.9。使用本 Worktree 源码及 ScriptedModel 离线复验。运行时改动仅涉及 [loop.py](../../../src/tuagent/loop.py) 的请求准备逻辑。

## 复现与修复

先只在 [test_token_budget.py](../../../tests/test_token_budget.py) 新增 `test_run_honors_overridden_prepare`。子类仅重写 `prepare()`，返回系统提示为 `custom` 的请求和估算 100。基线运行循环直接调用 `prepare_with_stats()`，首个断言失败，模型收到 `original`。

修复后，运行循环在子类重写了 `prepare()` 时调用该方法，校验返回消息的工具配对，并把返回的估算用于用量校准。复验中模型收到 `custom`，输入用量设为 150 时校准系数为 1.25，原始用户消息不变。另一用例返回缺少回执的调用，运行结果为 `context_transform_error`，模型调用次数为零，历史仅含原始用户输入。

沿用基类 `prepare()` 的路径继续使用 `prepare_with_stats()`，保留逐轮统计、用量误差与超限记录。旧接口仅返回请求和估算，成功时该轮 Trace 的 `projection` 为 `None`，不重复投影推算统计。自定义实现仍负责自身的预算与压缩策略。

## 验证

```bash
source .venv/bin/activate
export PYTHONPATH="$PWD/src:$PWD/tests"
python -m unittest tests.test_token_budget.RunBudgetTests.test_run_honors_overridden_prepare -v
python -m unittest tests.test_token_budget tests.test_context_and_session tests.test_diagnosis_record tests.test_diagnosis_plan -v
python -m unittest discover -s tests -v
ruff check .
```

| 检查 | 结果 |
|---|---|
| 最小回归 | 修复前失败，修复后通过 |
| 专项测试 | 56/56 通过，含默认投影统计、结构化回执、历史与归档核验 |
| SDK 全量 | 206/206 通过，13.336 秒 |
| Ruff 0.15.21 | 全仓通过 |
| 额外使用 Ruff 0.17.8 检查两个变更的 Python 文件 | 与基线相同，loop.py 有 5 项既有告警，测试文件无告警 |

# Stage J 端到端诊断基准验收

[v4.0 Harness · 任务进度](../../progress/2026-12-07-001-harness-engineering.md) · `d9f0675`

2026-12-07 在仓库根目录使用 PowerShell 执行。数据取自冻结的四设备遥测快照和四条手册条目。每次评测在临时目录构建 SDK 规则索引，每题每次试验都新建诊断 Agent，实际执行工具并从提交的消息历史评分。三个故障任务的归档结果来自 `submit_diagnosis_record` 的核验回执。

## 实测命令

| 命令 | 退出码 | 实测结果 |
|---|---:|---|
| `python -m unittest discover -s tests -v` | 0 | 160 项通过，耗时 16.370 s，其中 Stage J 新增 10 项 |
| `python -m tests.diagnosis_eval.runner --mode offline-smoke` | 0 | 20/20 题通过，自动对比离线基线，四项门禁均通过 |
| `ruff check .` | 0 | `All checks passed!` |

烟测生成 `build/diagnosis_eval/offline-smoke.json` 和同名 Markdown。JSON 保留逐题每次试验的断言、工具序列、轮数、耗时、Token 与费用。两种报告均列出全量、dev 和 holdout 汇总。原始回复、密钥及连接配置不写入报告。[冻结基线](../../../tests/diagnosis_eval/baseline_offline.json) · [指标与门禁协议](../../../tests/diagnosis_eval/protocol_v1.json)

## 基准结果

| 指标 | 本次结果 |
|---|---:|
| dev / holdout | 11/11、9/9 |
| 必选工具召回 / 禁用工具违例率 / 无效参数率 | 100% / 0% / 0% |
| 触发点、计数、图表数值核验 | 9/9 |
| 同码原因原句、文档号与页码核验 | 6/6 |
| 归档接受 / 文案净化 | 3/3、20/20 |
| 中位轮数 | 2 |
| P95 单题耗时 | 10.079 ms，基线 7.151 ms，差值 +2.928 ms |
| 模型 Token / 估算费用 | 0 / 0 USD |

题集覆盖 F30002 母线过压、F07011 超温伴 A07910 前兆、F07900 堵转、零事件、无采样、未收录代码、未选设备和纯手册查询。故障题在同窗安排两次触发，核验最近一次的时间、行 ID 与物理量。24 小时和 7 天报告各核对一次完整窗口读取、六个章节、状态时长、双序列事件数、母线电压趋势与空桶。题集与两份快照用 LF 归一化 SHA-256 冻结。[任务集](../../../tests/diagnosis_eval/tasks_v1.json)

## 退化拦截与多轮口径

- 正反例均走 SDK 实际回执。篡改数值、单位、触发行、同码引文或页码，替换归档状态，重复整窗读取、截断回执、错位标签、空桶填零，均触发相应断言失败。
- 对同一冻结协议、任务顺序、模式及试验次数进行 A/B 比较。通过率下降或禁用工具违例率上升即拦截。P95 增量超过 150 ms 与基线 50% 中的较大值、估算费用增幅超过 20% 也拦截。门禁指标缺失时拦截。四个阈值均覆盖边界与越界测试。注入退化脚本时 CLI 保留两份报告并返回 1。
- 使用本地模型替身走多轮评测路径。同一澄清题第一次成功、第二次失败时，`pass@1=1`、`pass^2=0`、总体通过率为 0.5。两次共 220 Token，测试单价下费用为 0.0005 USD。任一模型轮未报告 usage，整次及整组用量与费用显示缺失。[回归测试](../../../tests/test_diagnosis_eval.py)

## Live 使用范围

live 模式也使用同一遥测快照与临时手册索引。模型适配器沿用已有可选 `chat-completions` extra，从进程环境读取 `TUAGENT_BASE_URL`、`TUAGENT_API_KEY`。首次运行写基线，同参数运行候选并传 `--compare`。如需自定义模型单价，两次使用同一 `--pricing` JSON 表，按模型名提供每百万 Token 的 `input` 与 `output` 美元单价。

```powershell
python -m tests.diagnosis_eval.runner --mode live --model deepseek-chat --trials 3 --out build/diagnosis_eval/live-a.json
python -m tests.diagnosis_eval.runner --mode live --model deepseek-chat --trials 3 --compare build/diagnosis_eval/live-a.json --out build/diagnosis_eval/live-b.json
```

本轮验证使用离线脚本及本地替身，真实模型质量、方差、延迟和账单仍待 live 实测。全部数据读取均发生在本地夹具内，未连接真实 dcma。本次改动仅涉及测试与 Stage J 文档，零新增依赖。

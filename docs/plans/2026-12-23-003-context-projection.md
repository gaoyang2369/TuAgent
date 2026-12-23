# 003 模型上下文压缩与证据保留 · 实施计划

[子任务与交接](../progress/2026-12-23-003-context-projection.md) · P0 · 批次 A · [质量评审](../intent/2026-12-23-001-quality-review.md) · [验收口径](../architecture/2026-12-23-001-quality-contract.md)

预算紧张时仍让模型读到完整可解析的工具摘要和用户最新约束。原始历史继续承担回放与归档核验。

- 前置条件　无前置开发依赖
- 负责范围　SDK 上下文、模型请求与诊断工厂
- 代码入口　`src/tuagent/{context,loop,agent}.py`、`src/tuagent/diagnosis/runner.py`、`tests/test_token_budget.py`、`tests/test_context_and_session.py`
- 协作边界　只变更 SDK 模型投影与配置接口。数据库、前端分页交给 008，Web 工厂接线集中协调。

## 实施思路

1. 冻结三类输入。短会话无需压缩，长会话含设备与时间纠正、并行工具和多次加载 Skill，极小窗口连最小摘要也放不下。记录预算构成及各级压缩命中率。
2. 对结构化结果按字段降级，优先保留状态、来源、设备、时间、引用定位和需复查提示。原文回取后才能引用被折叠的数值。按调用批次保留配对，跨批次重复 ID 不能串用。
3. 仅对同作用域、同版本、内容相同且成功的 Skill 去重，保留最近有效规划和用户纠正。不可满足预算时在发起模型请求前明确报告超限。
4. 分开配置模型窗口、输出预留与可选的单次运行预算，标明实际用量反馈和估计误差。保留既有默认值，先测量再定调整幅度。

## 验收条件

- 限额 230、60 和重复 Skill 的边界均产生完整有效投影或明确超限，禁止空白代替、残缺 JSON、丢失工具配对。短会话输入保持等价。
- 原始消息与归档核验结果不受投影修改。切设备、改时间、撤回前述假设后，旧事实不得被当作新证据。
- 按长度报告估算量、实际用量或未知、投影耗时、内存与超限次数。真实模型压缩前后对照归入 010。

**验证入口**　`PYTHONPATH=src:tests python -m unittest tests.test_token_budget tests.test_context_and_session tests.test_diagnosis_record tests.test_diagnosis_plan -v`，附完整 SDK 回归。

**回退与保留**　投影可独立回退，无数据迁移。结构化结果无法安全缩短时保留明确失败路径。

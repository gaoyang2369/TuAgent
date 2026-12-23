# v3.1 Stage F 验收记录

[v3.1 实机精修 · 任务进度](../../progress/2026-12-01-003-product-v3-1-refinement.md) · `187d7db`

- 日期：2026-12-01（Asia/Shanghai）
- 范围：核心 SDK、后端模型可见回执、相关测试及交接文档。
- 基线：`d0329be`；Stage G 保持待实施，未修改 `frontend/`。

## 验证结果

| 工作目录 | 命令 | 结果 |
|---|---|---|
| 根目录 | `python -m unittest discover -s tests -v` | 145 项通过，12.930 s，退出 0 |
| 根目录 | `ruff check .` | All checks passed，退出 0 |
| `backend/` | `.venv\Scripts\pytest -v` | 78 项通过，21.09 s，退出 0 |
| `backend/` | `.venv\Scripts\ruff check .` | All checks passed，退出 0 |

核心在原 139 项基础上增加 6 项；后端在原 73 项基础上增加 5 项。原有手册/遥测证据、事件计数、覆盖率、鉴权、防 IDOR、SSE、停止与历史恢复等回归通过。只更新了新规明确改变的旧断言：整数步骤 ID、事件桶紧凑结构、Skills 去重及 Markdown 展示。

## 健康汇总体积与参数契约

`test_default_eight_signals_seven_days_fit_without_truncation` 使用每 3 s 一个采样点的完整七天内存数据，包含全部默认 8 信号、周期性故障与报警。测量 UTF-8 编码后的 SDK 原始模型回执，发生在 Web 净化之前。

| 窗口 | 有效点数 | 回执字节数 | 桶宽（严格 int） | 完整统计信号 | 趋势信号 | 截断 |
|---|---:|---:|---:|---:|---:|---|
| 24 h | 28,800 | 13,118 | 3,600 s | 8 | 4 | 否 |
| 7 天 | 201,600 | 13,769 | 21,600 s | 8 | 4 | 否 |

验收门槛采用本次用户明确要求的 **小于 16 KB（16,384 字节）**；原规划小于 10 KB 是估计值，本轮不作该承诺。上述字节数对应确定性测试数据，不代表任意高基数报码或超长数值都能保留完整图表。

- `signal_stats` 保留全部请求信号。超过四个信号时，趋势依次优先选择 `dc_voltage`、`speed_actual`、`current_actual`、`motor_temp`，不足按请求顺序补齐；不超过四个时保留请求顺序。
- 事件桶只含 `label`、`start_ms`、`fault_triggers`、`alarm_triggers`，短桶标签保留秒。300 s 和 21,600 s 均输出整数。
- 超限回退优先裁剪趋势；最后一个趋势信号移除后，不留下空 `trend_buckets`。回退只裁剪模型视图，完整统计仍保留于原始 `details`；既有高基数超限测试继续通过。
- `SummaryArgs` 接受 300.0、21600.0，拒绝 300.5、字符串、布尔、非有限值及越界值；JSON Schema 和工具说明明确绝对窗口与相对窗口互斥。
- `PlanArgs` 拒绝空白目标/标题、重复 ID（含整数 1 与字符串 "1" 的冲突）；整数 ID 转字符串，布尔及浮点 ID 仍拒绝。

## Web 净化与归档证据链

`AgentFactory` 在手册索引路由配置后调用 `configure_tool_sanitizer`，使用公开 `ToolRegistry.wrap_handler`，保留工具声明、参数模型、只读属性及超时行为。

- 只解析并复制 `ToolOutput.content`，不从完整 `details` 重建回执，不扩展已裁剪的可见证据。原始 `details` 对象及错误标志保持不变；非 JSON 错误文本原样返回。
- 遥测剥离源验证说明、源哈希与库名，以及字段验证状态、范围说明、定义来源与哈希；含内部来源措辞的字段描述改为客观信号说明，添加设备显示名，删除冗余 `metadata_view` 提示。
- 保留 `source.table_name`、`source.profile_version`、全部业务 `ref`、单位、数值、有效性标记和分页游标。手册保留 `reference` 全字段、`applicability.status`、原因原文、`hits` 及多版本候选项。
- `G120_SIM` 入参在调用实际手册处理器之前转为 `SINAMICS G120`；递归剥离 `simulation` 与包含内部候选说明的 `applicability.note`。手册 SDK 原始契约保持原样。
- 单索引与“主索引 + 空私有索引”各完成一条实际工具集成链路：五个遥测工具、两个手册工具 → 净化回执进入 Agent 历史 → 原始点、桶均值、健康均值/峰值、事件及手册原因组成记录 → `submit_diagnosis_record` 返回 `accepted`。
- 净化结果不含 `simulator`、`模拟`、`仿真`、`dictionary_consistency_only`、`simulation_assumption`；错设备、错版本、改数值与伪造手册引文仍被证据核验拒绝。原始 SDK `details` 中的验证元数据保留，断言通过。

## 报告规程与展示

通用事实纪律、默认窗口、设备选择、无过程旁白与时长单位集中在 `runner.py`；四份 Skills 仅保留业务取证、归档和图表规程。保留公开 `FAULT_DIAGNOSIS` 常量，由唯一 Skill 正文生成，避免重复维护及破坏 SDK 导入兼容性。

运行报告仍有六章节，参数评估要求依据波动、温升及事件关联给出工程判断；第六节限 2～3 行统计时段、完整度和手册版次。数值、事件、代码、引文、图表点必须来自工具回执，空桶保持 null。

Markdown 渲染支持可选设备别名和中文手册适用状态，隐藏底层标识与长引用；结构化记录完整保留核验引用。时长转换为 h / min / s（566,493,000 ms → 157.359 h），不修改原记录或传入别名。默认别名与自定义别名均覆盖测试。

## 工程边界与后续

- 无核心反向依赖、无新增依赖、无数据库模型/迁移或线上结构变更；遥测读取路径保持只读。
- 手册仍由既有 `index_dirs` 按当前用户和共享范围选路；会话、消息、归档与 Trace 的 Service 权限逻辑未改变，既有隔离测试全部通过。
- 验证使用内存遥测、离线模型、临时手册索引及业务 SQLite；未访问真实模型、工业遥测库或线上业务库，未读取/修改环境密钥文件。
- 初轮发现移除重复 Prompt 文本影响公开常量导入，已保留常量并复用 Skill 正文修复。新后端测试最初遇到 pytest 共用临时目录权限问题，已复用仓库现有隔离临时目录 fixture；最终四项命令全部通过。
- Stage G 与真实模型输出风格复验待后续任务执行；本次仅完成 Stage F 本地提交，不推送远端。

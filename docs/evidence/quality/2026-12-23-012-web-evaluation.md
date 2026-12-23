# 005 Web 多轮诊断与权限离线验收

[专项进度](../../progress/2026-12-23-005-web-evaluation.md) · [计划](../../plans/2026-12-23-005-web-evaluation.md) · [联合口径](../../architecture/2026-12-23-001-quality-contract.md) · [测试入口](../../../backend/tests/test_web_evaluation.py)

**离线验收通过。** 新增 5 项、关联 34 项、后端全量 184 项均通过，三组有重叠。全量耗时 99.65 秒，Ruff 通过。全量产生 1 条 Starlette TestClient 使用 HTTPX 的弃用警告和 101 条 Alembic 警告。后者提示 SQLite 重建 users 表会省略反射得到的未命名 CHECK 约束。迁移往返测试通过，未修改迁移。本人撤权后可见旧设备标记的范围仍需 008 复核。

## 环境与复跑

运行号 `web005-20261223-155153`，北京时间 2026-12-23 15:51:53 开始。基线 `78e6b3a`，验收提交 `be4c502`，启动时工作区干净。测试代码和夹具由该提交固定。新增用例文件 SHA-256 为 `b8dd177b1b87d76af8fb584cdc62b51d9bebad4e6e834db9756c88021284b0ce`。

在 [005 独立 Worktree](../../architecture/2026-12-23-003-batch-b-worktrees.md) 根目录复跑。Linux x86_64，Intel Core i9-13900K，Python 3.12.9、pytest 9.2.0、FastAPI 0.168.4、HTTPX 0.29.0、SQLite 3.45.3、SQLAlchemy 2.0.59、Alembic 1.20.1、Ruff 0.17.8。

```bash
source .venv/bin/activate
export PYTHONPATH="$PWD/src:$PWD/tests"
python -m pytest backend/tests/test_web_evaluation.py -v --durations=0
python -m pytest backend/tests/test_agent_factory.py backend/tests/test_checkpoint_and_idempotency.py backend/tests/test_rbac_device_scope.py backend/tests/test_auth_and_isolation.py -v
python -m pytest backend/tests -v
ruff check backend
```

| 环境 | 执行 | 判定 |
|---|---|---|
| 脚本模型、真实 Web 服务层、每例独立临时 SQLite 和存储 | 新增 5 项用时 9.22 秒，关联 34 项用时 11.76 秒 | 均通过，见下文的 Trace 可见性复核项 |
| 真实模型加冻结数据 | 未运行 | 不适用，留给 010 |
| 真实部署 | 未运行 | 不适用，未验证代理和生产计费 |

本地日志为 `build/005.log`、`build/related.log` 和 `build/backend.log`，未提交。夹具按下列顺序连同测试文件计算 SHA-256，结果为 `441190cc4b3c42a6be7ef42aa872ed715f4a600860d53c9b689f6745e4cbe76b`。合成 PDF 和索引随临时库销毁。

```bash
cat backend/tests/test_web_evaluation.py backend/tests/{test_manuals,test_tool_sanitizer,test_realtime_monitor,test_checkpoint_and_idempotency,test_conversations}.py tests/fakes.py | sha256sum
```

按 `diagnosis-report-v2` 的题号、题次、执行与判定分开记录。评分依据为提交内 pytest 断言。本轮是确定性回归，每例一次，计划、尝试、完成、可评分和符合预期均为 5 项，按尝试及按完成计均为 100%。其中一项专门检查错误能否被识别。无对照模型、无线上质量结论，未用候选或争议标注。额外执行不带 PYTHONPATH 的 `pytest backend/tests/test_web_evaluation.py -q` 也通过 5 项。

## 逐题与逐轮

下表耗时取 pytest 的 call 阶段，包含接口和数据库操作。S 为独立会话，U 为用户输入，同一行各组按顺序对应运行。测试用 SSE 的 run_id 关联消息、Trace、归档，报告仅保留匿名标记。各模型完整回复固定输入 3、输出 2 个 token。用量列为账目增量，未返回用量的请求单列为 `null`。未发生检索降级。

| task_id / trial | 匿名运行 | 模型轮数 | token 增量 | 耗时 | 执行与判定 |
|---|---|---|---|---|---|
| device / 1 | S1 U1、U2、U3、U4 | 1、2、2、2 | 5、10、10、10 | 1.85 s | 完成，通过 |
| wrong-device / 1 | S1 U1、U2、U3 | 1、2、2 | 5、10、10 | 1.39 s | 完成，U3 回答错误，断言准确拦截 |
| manual / 1 | S1 U1、U2、U3 | 2、3、2 | 10、15、10 | 1.88 s | 完成，通过 |
| scope / 1 | S1 U1、S2 U1、S3 U1、S1 U2 | 4、1、2、1 | 20、5、10、5 | 2.15 s | 完成，隔离与撤权检查通过 |
| recovery / 1 | S1 U1、续跑、S2 U1 | 2 轮入账且第 3 轮挂起、1、3 | 10、5、15 | 1.32 s | 中断符合注入预期，恢复与重放通过 |

前四项通过真实 AgentFactory、start_run、工具守卫、历史装载、事件和落库。替换模型为 [ScriptedModel](../../../tests/fakes.py)，遥测为 MonitorTelemetry 加 ReceiptTelemetry 单位元数据，手册为测试 PDF 在临时目录生成的固定规则索引。提示词和工具清单沿用基线，默认上下文 64000、预留 4096，工具超时 30 秒，Web 运行上限 180 秒。无真实采样参数、预热或共享检索缓存。按轮核对模型消息、工具参数、回执、SSE 文本、最终消息、Trace 工具顺序、归档数量和配额。没有测量分层延迟或长历史压缩。

### 设备与反例

- A 对应 1#，B 对应 3#。U1 未设默认设备，只澄清，读取 0 次。U2 选择 1#，U3 纠正到 3#。两轮均查直流母线电压，实际扫描区间为 [T−60 s, T)，合成样本在 T−30 s，分别为 501 V、781 V。T 固定为 1796132875000 ms。比较模型收到的完整前序消息、调用与回执，并核对两种回执视图中的设备、单位和读数。
- U4 只追问最近十秒，目标仍为 3#。区间 [T−10 s, T) 返回 `no_coverage` 和 0 个点，用户收到无法判断健康状态的说明。四轮共 14 条消息，无归档，另一账号用量不变。
- 反例只改 U3 脚本最终回答。实际调用仍查 3#，SSE 和最终消息同时错答 1# 的旧值。测试要求失败信息同时匹配 `device/1 U3`、预期 3# 与实际 1#，其他断言异常不能算通过。该项验证测试可识别错误，未验证线上模型会自行纠正。

### 手册证据与归档

以 F30002 的文档、版次和 PDF 物理页编码，旧版 O 为 Drive / 2025 / 1，新版 N 为 Drive / 2026 / 2。两份合成 PDF 原因摘录不同。查码用 lookup_drive_code，指定版本后用 search_manual 查询原因，默认上限 4。核对模型可见内容与原始回执、查码与摘录的完整 reference、引用原句、归档 JSON 和 Markdown。

| 运行 | 预期 | 候选 | 模型可见 | 回答引用 | 归档引用 |
|---|---|---|---|---|---|
| manual U1 | 明确版次前不选 | O、N | O、N | 澄清，无引用 | 无 |
| manual U2 | N | N | N | N | 无 |
| manual U3 | N | 无新检索 | 历史 N | N | N，3# 唯一一条 |
| scope S1 U1、U2 | N | 首轮 N | N、历史 N | N、N | 首轮 N，追问无新增 |
| scope S3 U1 | 无 | 私有索引为空 | 无 | 无 | 无 |

其余运行没有手册检索，五处手册证据均不适用。scope 中两账号均获授权访问 3#，只有原账号拥有私有手册。同账号新会话 S2 和第二账号 S3 首次请求均只收到本轮问题。切回 S1 后完整恢复原历史。跨账号访问原会话、归档及导出、原始回放、新请求、续跑、原键重放均为 404。管理员只保留 1# 后，同一组请求均为 403，未受影响的 S2 仍可读。改为游客后再次拒绝。每组核对模型调用、消息、归档、Trace 计数与账目，未见新增写入或扣费。

### 需 008 复核的 Trace 范围

最小复现见 `test_private_history_and_revocation`。工程师获授权 A、B，无默认设备，提交 B 归档。管理员撤回 B，原令牌读取 `GET /runs/{run_id}/trace`，再降为游客重试。额外核对两次均返回 200，`spans_json.access_scope` 仍包含历史 allowed A、B 和 used B。[Trace 详情](../../../backend/app/api/v1/traces.py)校验归属，[原始回放](../../../backend/app/services/flight_recorder.py)另查当前授权。跨用户读取 Trace 为 404，未看到私有引文或页码外泄。

按联合口径，撤权后应复核受限来源的可见性。现有契约未单独明确本人历史设备标记能否保留。建议明确是否过滤这些字段或拒绝详情请求。测试保留私有内容不得外泄的断言，未把历史标记必须可见设为通过条件。未改生产实现。

### 断流、恢复和幂等

复用 [PauseAfterArchive](../../../backend/tests/test_checkpoint_and_idempotency.py) 与 [脚本工厂](../../../backend/tests/test_conversations.py)，替换模型、工厂和事件扫描工具，保留真实 Agent、归档校验、ASGI、检查点、恢复和账目。用测试单价每百万输入 10、输出 20 美元检查估算值。

1. 已提交 scan、submit 两个回执，5 条消息、1 条归档、10 token。第三个模型请求挂起，用量 `null`。同键同请求返回 409 SESSION_BUSY 并关联原运行，同键异请求返回 409 IDEMPOTENCY_CONFLICT。比较数据库快照与调用计数均无变化。
2. 在该检查点复制临时 SQLite。原实例收到 ASGI 2.4 的 http.disconnect，客户端已收到两个工具结束事件，未收到归档终帧。结算为 cancelled，运行注册释放。副本启动新应用后原运行标记为 failed / process_interrupted。两条路径各自重放原键，均返回原归档、原运行、可续跑和原 10 token，账目保持 0.000140 美元，无新调用。
3. 在副本续跑，模型收到原 5 条消息及两个回执，仅追加一条最终消息和 5 token。续跑键重放给出相同运行和回答，无重复归档。原运行键用于续跑发生冲突。新会话同键独立运行，新增 6 条消息、1 条归档、15 token，重放不再写入。副本总计 30 token，0.000420 美元。只比较重放的运行、结果和副作用。

未覆盖真实模型、厂家文档或向量服务、生产数据库、浏览器、Nginx 断网、操作系统杀进程、多实例争用、运行中即时撤权、跨日配额和真实计费。未使用 Docker 或生产配置。

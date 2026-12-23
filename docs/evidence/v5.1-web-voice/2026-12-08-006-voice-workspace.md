# Web 语音 · Stage V2 · 2026-12-08

[v5.1 语音与录音修复 · 任务进度](../../progress/2026-12-08-002-web-voice-interaction.md) · `fd1389f`

| 验证入口 | 结果 |
|---|---|
| 根目录 `python -m unittest discover -s tests -v` 与 `ruff check .` | 186 项通过，Ruff 通过 |
| backend 虚拟环境 `pytest -v` 与 `ruff check .` | 149 项通过，Ruff 通过 |
| frontend 的 `npm run typecheck`、`npm run lint`、`npm test`、`npm run build` | 218 项 Vitest 通过，类型、Lint 和生产构建退出 0 |
| frontend 的 `npm run test:e2e` | 35 项 Chromium 回归通过，包含真实 FastAPI 健康检查 |

新增 7 项前端用例，覆盖唤醒前缀与连说、完整状态转换、播报打断、350 毫秒回声保护、8 秒追问、停止运行、拒绝授权、非安全上下文和迟到授权的轨道清理。服务端与浏览器对无外侧竖线的双列表格均有回归。语音限流在同一事件循环计数，另以同一账号并发 8 次请求验证限额 3 的结果为 3 次成功、5 次 429。

4 项新增浏览器用例通过实际 AudioWorklet 输入合成音频，验证输出 WAV、按住说话单次提交、按运行匹配最终回答、停止播报和释放轨道。监控页在 390px 下由唤醒词连说启动一次带当前设备的会话。游客场景通过 KWS Worker 的上游接口替身触发唤醒，沿普通 runs 链路取得权限答复，并播放服务端返回的测试 MP3。工作台在两个宽度均显示停止播报按钮，页面无横向溢出。[1280px 工作台](images/web-voice-1280.png) · [390px 工作台](images/web-voice-390.png)

采用计划允许的原生 Web Audio 能量 VAD。KWS 和 AudioWorklet 资源在启用麦克风后加载。本地模型可选，缺省使用有声短句联网匹配。前端依赖清单和锁文件保持原版本。[配置与模型放置说明](../../architecture/2026-12-08-003-web-voice-interaction-spec.md#6-v51-启用与本地唤醒模型部署)

本轮语音识别与合成上游使用模拟响应，KWS 浏览器测试验证 Worker 加载与调用协议。真实 WASM 模型命中率、现场麦克风回声、云 ASR/TTS 延迟与音质仍待实测。构建保留既有 ECharts 分包体积提示，后端 SQLite 迁移保留旧匿名 CHECK 提示。

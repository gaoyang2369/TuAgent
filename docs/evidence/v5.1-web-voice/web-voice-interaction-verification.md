# v5.1 Web 语音交互验收

## Stage V1 · 2026-12-08

基线为 v5.0 P3 提交 `a1559da`。在 backend 虚拟环境执行 `pytest -v`，148 项通过。运行 `ruff check .` 通过。7 项新增用例覆盖短码与设备纠偏、图表和长报告净化、游客鉴权、分用户窗口、音频大小与 MIME、密钥脱敏和浏览器播报回退。使用 httpx 模拟上游，验证 OpenAI SDK 实际生成的转写/合成请求及 MP3 响应。业务库为临时 SQLite，Alembic 仍提示重建 users 时舍弃旧匿名 CHECK。

代理关闭请求体缓冲。ASR 在鉴权后按累计字节限制 multipart 读取，并将内存暂存阈值设到整个请求上限。语音接口只做转写和合成。Docker 配置采用仓库现有根目录模板。真实云服务延迟、识别率与音色待联调。

## Stage V2 · 2026-12-08

| 验证入口 | 结果 |
|---|---|
| 根目录 `python -m unittest discover -s tests -v` 与 `ruff check .` | 186 项通过，Ruff 通过 |
| backend 虚拟环境 `pytest -v` 与 `ruff check .` | 149 项通过，Ruff 通过 |
| frontend 的 `npm run typecheck`、`npm run lint`、`npm test`、`npm run build` | 218 项 Vitest 通过，类型、Lint 和生产构建退出 0 |
| frontend 的 `npm run test:e2e` | 35 项 Chromium 回归通过，包含真实 FastAPI 健康检查 |

新增 7 项前端用例，覆盖唤醒前缀与连说、完整状态转换、播报打断、350 毫秒回声保护、8 秒追问、停止运行、拒绝授权、非安全上下文和迟到授权的轨道清理。服务端与浏览器对无外侧竖线的双列表格均有回归。语音限流在同一事件循环计数，另以同一账号并发 8 次请求验证限额 3 的结果为 3 次成功、5 次 429。

4 项新增浏览器用例通过实际 AudioWorklet 输入合成音频，验证输出 WAV、按住说话单次提交、按运行匹配最终回答、停止播报和释放轨道。监控页在 390px 下由唤醒词连说启动一次带当前设备的会话。游客场景通过 KWS Worker 的上游接口替身触发唤醒，沿普通 runs 链路取得权限答复，并播放服务端返回的测试 MP3。工作台在两个宽度均显示停止播报按钮，页面无横向溢出。[1280px 工作台](images/web-voice-1280.png) · [390px 工作台](images/web-voice-390.png)

采用计划允许的原生 Web Audio 能量 VAD。KWS 和 AudioWorklet 资源在启用麦克风后加载。本地模型可选，缺省使用有声短句联网匹配。前端依赖清单和锁文件保持原版本。[配置与模型放置说明](../../architecture/web-voice-interaction-spec.md#6-v51-启用与本地唤醒模型部署)

本轮语音识别与合成上游使用模拟响应，KWS 浏览器测试验证 Worker 加载与调用协议。真实 WASM 模型命中率、现场麦克风回声、云 ASR/TTS 延迟与音质仍待实测。构建保留既有 ECharts 分包体积提示，后端 SQLite 迁移保留旧匿名 CHECK 提示。

## Stage V2.1 · 2026-12-08

| 验证 | 结果 |
|---|---|
| 核心 `python -m unittest discover -s tests -v`、根目录 `ruff check .` | 186 项通过，Ruff 通过 |
| backend 虚拟环境 `pytest -v`、`ruff check .` | 165 项通过，Ruff 通过 |
| frontend 的 `npm test`、`npm run typecheck`、`npm run lint`、`npm run build` | 232 项通过，类型检查、ESLint 和生产构建退出 0 |
| frontend 的 `npm run test:e2e` | 36 项 Chromium 回归通过，包含真实 FastAPI 健康检查 |

**云端错误。** 使用 HTTP 传输替身驱动 OpenAI SDK，分别验证 ASR、TTS 的 401、403、402、429、读超时、连接错误及通用 500。检查客户端中文信息、429 的 Retry-After 和实际输出的 JSON warning。日志可按请求 ID 关联，并包含上游状态、提供方、脱敏模型名和服务地址的源。测试确认凭据、URL 用户信息、路径、查询参数和上游错误正文均未出现在 warning 与 API 响应中。本轮没有调用用户的云端账户。

**本地转写。** 临时目录中安装 `sherpa-onnx 2.0.3`，使用官方 `sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17` 的模型与 `test_wavs/zh.wav`，调用本地提供方执行 CPU 推理，得到“开饭时间早上9点至下午5点。” 软件包与模型下载后，推理读取本地文件。替身单测另覆盖未安装软件包、模型文件缺失、输入格式错误、波形归一化、并发首次请求只初始化一次及工业词纠偏。项目虚拟环境及依赖清单保持原状。[官方模型与样本](https://k2-fsa.github.io/sherpa/onnx/sense-voice/pretrained.html)

**浏览器录音。** 16、44.1、48 kHz 输入验证 0.349 秒噪声被丢弃，0.35 秒人声保留，末尾静音累计 1.1 秒后才提交。44.1/48 kHz 单测验证手动停顿、最终 16 kHz 样本数及大小上限，44.1 kHz 另核对非整数位置的插值。Chromium 延迟配置返回，在初始化期间长按后松手，麦克风就绪后仍进入手动录音，停顿后点击结束才上传一次。

**待命恢复。** 回归覆盖语气词、限定句首的近音别名、瞬时网络错误、429、超时和空转写后继续接受唤醒，以及认证、余额和不可用错误释放麦克风。浏览器使用合成音轨，物理麦克风和车间噪声下的表现仍待现场复测。

## 浏览器语音反馈

2026-12-08，基于 `acf247a`。在 `frontend/` 运行以下验证。

| 命令 | 结果 |
|---|---|
| `npm run typecheck`、`npm run lint` | TypeScript、ESLint 均退出 0 |
| `npm test` | 25 个文件、241 项通过，本轮新增 9 项 |
| `npm run build` | 生产构建成功，Vite 仍提示 charts 分包超过 500 kB |
| `npm run test:e2e -- --grep "V2 \|V2\.1\|voice input shows mic level"` | 6 项 Chromium 语音回归通过，覆盖工作台、监控页及 390px 布局 |

- **转写等待与空结果**。延迟 ASR 返回时，松手后立即显示“识别中…”。开关待命两种情况下，空白转写均提示“未识别到有效语音，请检查麦克风输入或靠近麦克风重试”。单测另覆盖麦克风未返回任何帧、重开后收到旧响应，以及转写中止指令期间分析先结束。
- **收音电平与弱声**。在 16 和 48 kHz 输入下，RMS 为 0.005 的信号持续 0.35 秒可触发人声检测。电平按约 100ms 的窗口更新，静音归零，满幅输入为 1。原有短噪声过滤和结束静音时长回归通过。
- **联网待命**。未命中唤醒词时显示所听短句并保持待命。单测验证最后一次回显持续 3 秒，旧定时器不会清除后续问题。Chromium 使用合成麦克风音轨、真实 AudioWorklet 和模拟 ASR，验证可见电平、等待状态、空结果、字幕消失以及未命中时诊断请求数为零。物理麦克风在车间噪声下的拾音表现仍需现场复测。


## Stage V3.1 · 实时唤醒后端（2026-12-08）

基线 `0889af9`。核心 unittest 186 项、后端 pytest 168 项通过，仓库与后端 Ruff 均通过。测试覆盖 JWT 签票、过期与重放拒绝（4401）、同用户替换（4409）、64 KiB 帧限制、空闲回收、命中重置与 ASR/TTS 客户端生命周期。票据和 ASR 分别计数。进程内票据与连接注册表使用部署现有的单 worker。

在 Windows CPU 上实际运行标准库下载脚本。使用临时安装的 sherpa-onnx 2.0.3，将系统中文合成的「你好小图」以 16 kHz PCM 分帧输入官方 KWS，命中「你好小图」。同一合成短句经预热的 SenseVoice INT8 三次输出「你好，小图。」，服务层耗时为 127、94、90 ms。以上为内存输入的模型测试，现场麦克风的命中率和端到端延迟待测。

从仓库根目录运行 `backend/.venv/Scripts/python -m pip install sherpa-onnx`，再运行 `backend/.venv/Scripts/python backend/scripts/setup_local_voice.py`。将输出的配置合并到 `backend/.env` 后重启服务。脚本支持 `--only kws|asr|all` 与 `--mirror <release-download-base>`，保留已有完整模型和自定义关键词。


## Stage V3.2

2026-12-08。工作台与监控页共用三级唤醒策略。未唤醒时，全屏浮岛隐藏。WebSocket 命中后播放双音提示，暂停推帧并保留最近约 300 ms 的音频以承接指令开头。指令停顿 1 秒转写，取消口令或 8 秒未开口均安静回落。联网 ASR 待命过滤空文本、标点和单字语气词，相邻上传至少间隔 1.5 秒。手动按住说话取得空结果时仍提示检查麦克风。

| 验证 | 结果 |
|---|---|
| 核心 unittest / 仓库 Ruff | 186 项通过 / 通过 |
| 后端 pytest / 后端 Ruff | 168 项通过 / 通过 |
| 前端 typecheck / ESLint / Vite 生产构建 | 全部通过；已有 charts 分包 620.15 kB，触发体积提示 |
| Vitest | 27 个文件，261 项通过。覆盖三次退避后降级、WASM 优先级、流式帧边界、语音开头保留、取消与静默超时、浮岛快捷操作 |
| Playwright Chromium | 全量 39 项通过。包含生产包经代理访问真实 FastAPI 健康检查、工作台与监控回归、真实 AudioWorklet 推帧与模拟 WS 命中 |
| 本地模型和浏览器串联 | 临时业务 SQLite 登录并签发真实票据；Chromium 经 Vite WebSocket 代理推送内存合成语音，「你好小图」触发收音，SenseVoice 以 150 ms 转写「查询设备电压。」，工作台提交同文。再连续输入「小图小图，查询设备电压。」一段合成音轨，命中第二个默认唤醒词，完整转写并提交「查询设备电压。」，服务层耗时 173 ms。拦截诊断运行以核对请求正文 |

桌面与手机分别验证激活前隐藏、四边光效、底部浮岛与发送按钮无重叠、减少动态效果及页面宽度。浏览器音源为合成音轨，物理麦克风、扬声器回声、现场误唤醒率和说完唤醒词后的延迟分布仍需现场采样。

[1280px 工作台唤醒截图](images/v52-stream-wake-1280.png) · [390px 工作台唤醒截图](images/v52-stream-wake-390.png)

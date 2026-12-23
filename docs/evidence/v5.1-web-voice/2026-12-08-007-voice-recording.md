# Web 语音 · Stage V2.1 · 2026-12-08

[v5.1 语音与录音修复 · 任务进度](../../progress/2026-12-08-002-web-voice-interaction.md) · `acf247a`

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

# ADR-014：v5.2 实时流式关键词唤醒（WebSocket KWS）、本地极速转写与类小爱全屏边缘唤醒感知
- **背景**：2026-12-08 真实浏览器与麦克风联调暴露出两类制约日常可用的体验瓶颈：
  1. **云端免费 ASR 队列抖动**：SiliconFlow 托管 `FunAudioLLM/SenseVoiceSmall` 在同一本机上实测响应耗时在 `2.3s～12.9s` 间大幅波动，且后端每次请求临时新建 `AsyncOpenAI` 客户端未复用连接池，导致「按住说话」体感忽快忽慢。
  2. **降级待命无法做到“实时唤醒 + 无缝接指令”且频发误报错**：浏览器端未手工编译 `sherpa-onnx` WASM 产物时只能回落“VAD 等停顿 1.1s → 整段上传 HTTP ASR → 等 2～13s 匹配关键词”模式，等待期间麦克风挂起会吞掉后半句指令；同时环境底噪触发低阈值 VAD 上传后返回空串 `""` 或纯标点 `"。"`, `STANDBY` 态仍弹出红色错误提示，且易打爆每分钟 30 次限流；此外唤醒成功后仅有一行 12px 小字状态，用户难以直观感知“已唤醒正在收音”。
- **决策**：
  1. **新增后端 WebSocket 流式 KWS 作为主力实时唤醒通道（无需编译 WASM）**：
     - 浏览器通过 `POST /api/v1/voice/wake/ticket`（JWT 鉴权）换取 30 秒一次性短效票据，再建立 `WS /api/v1/voice/wake/ws?ticket=...` 实时推送 16kHz Int16 PCM 分片（每 ~100ms 一帧）。
     - 后端采用 `sherpa_onnx.KeywordSpotter`（`sherpa-onnx-kws-zipformer-wenetspeech-3.3M`，官方预训练 CPU 模型，无需 Emscripten 编译）逐帧流式解码，说完唤醒词后 **150～300ms 内**即下发唤醒事件，不等待 1.1s 静音，并独立于 `/voice/asr` 限流计数。
     - 形成三级自动降级唤醒链路：`local_wasm`（浏览器本地 WASM）→ `server_ws`（后端流式 KWS，推荐主力）→ `server_asr`（VAD 短句 HTTP ASR 兜底）。
  2. **本地离线极速转写 + 云端连接池双优化**：
     - 提供幂等下载脚本 `backend/scripts/setup_local_voice.py`，将官方 KWS 3.3M 与 SenseVoice INT8 模型拉取至 `storage/voice_models/`（已 `.gitignore`），配合 `LocalSherpaASRProvider` 多线程与启动后台预热，实现恒定 **~200～450ms**、¥0 成本、零排队抖动的本地识别。
     - 云端 `OpenAICompatibleASRProvider` / `TTSProvider` 改为复用持久化 `AsyncOpenAI` 客户端并在应用 lifespan 退出时优雅关闭连接池，消除逐次 TCP/TLS 握手开销。
  3. **待命静默防误报与指令无缝承接**：
     - `STANDBY` 态下空识别、纯标点（如 `。`、`？`）及单字无意义语气词一律静默忽略，**绝不弹出红色错误提示**；唤醒进入 `LISTENING` 后紧接着录制用户指令，转写完成即同步回填输入框并自动提交（支持“取消/算了/没事了”口令撤销，超时未说话则柔和淡出回落待命）。
  4. **类“小爱同学”全屏边缘流光 + 柔光玻璃悬浮岛 + 动态呼吸光球（`VoiceOverlay.tsx`）**：
     - 待命态零视觉打扰；唤醒进入 `LISTENING` 瞬间触发全屏四边流动冷色极光渐变光带（`fixed inset-0 pointer-events-none`）、底部柔光毛玻璃悬浮岛与随麦克风音量实时跳动的动态呼吸光球，并按 `聆听 / 识别与分析 / 播报 / 8 秒追问` 切换光色与律动频率，严格遵守 `prefers-reduced-motion`、不拦截页面操作、在 1280px/390px 零横向溢出。
- **架构红线复核**：`src/tuagent/` 核心 SDK 与只读 `dcma` 零改动；无业务库表结构变更；音频流仅在内存中实时流转不落盘；`frontend/vite.config.ts` 与 `deploy/nginx.conf` 同步补齐 WebSocket Upgrade 代理支持。
- **详细规范与实施计划**：见 [流式唤醒规范](../architecture/2026-12-08-007-voice-streaming.md) 与 [实施计划](../plans/2026-12-08-003-streaming-voice.md)。


## ADR-014 修订 · v5.2.1 单入口语音输入（2026-12-08）

工作台与监控页通过「语音待命」开关接收指令。Alt+V 可从关闭或待命直接开始收音，再按一次提交。回答沿既有会话流显示为文本、表格和图表；语音输入提交后立即恢复待命。唤醒双音是 Web 端唯一声音反馈。

配置指明 `server_ws` 时直接连接后端 KWS。`server_asr` 配置保留浏览器本地 WASM 检测。收音端剥离句首残留的唤醒词，仅听到唤醒词时继续等待指令。后端语音合成作为显式启用的扩展保留，`VOICE_TTS_ENABLED` 默认关闭。[现行交互规范](../architecture/2026-12-08-003-web-voice-interaction-spec.md)

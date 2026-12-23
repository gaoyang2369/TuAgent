# 8. v5.2 实时流式关键词唤醒、极速本地推理与全屏唤醒感知（Stage V3）

> 本文保留该阶段的技术设计。当前交互与配置见 [语音规范](2026-12-08-003-web-voice-interaction-spec.md)。

> **关联决策**：[ADR-014](../product/2026-12-08-003-adr-014-streaming-voice.md)

2026-12-08 浏览器实机测试（`http://localhost:5173/workspace`）确认了 v5.1.1 在真实体验上的核心瓶颈：
1. **云端免费 ASR 排队波动**：同机连续调用 SiliconFlow `FunAudioLLM/SenseVoiceSmall` 实测延迟在 `2,315ms`、`3,174ms` 与 `12,872ms` 间大幅跳动；且后端每次请求临时实例化 `AsyncOpenAI` 客户端，未复用 HTTP/TLS 连接池。
2. **非流式待命吞字与误报错**：缺少 `/voice/kws/` WASM 时只能走“停顿 1.1s → HTTP ASR 等 2～13s → 文本匹配”，等待期间麦克风暂停导致紧随唤醒词的指令丢失；环境音触发低阈值 VAD 返回 `""` 或 `"。"` 后，`STANDBY` 态仍向界面写入红色 `voice-error`（“未识别到有效语音…”），高频触发还容易撞上 30 次/分钟限流。
3. **缺少直观唤醒视觉反馈**：当前仅在输入区上方显示 12px 文本状态，唤醒后用户难以第一时间感知“已进入指令收音态”。

### 8.1 实时流式唤醒架构（后端 WebSocket KWS + 三级自动降级）

为摆脱“Windows 本地手编 Emscripten WASM”的高门槛，同时实现 **150～300ms 级真·实时流式唤醒**，在既有端侧 WASM 与 HTTP 降级之间引入 **后端 WebSocket 流式 KWS（主力模式）**：

| 优先级 | 模式标识 (`kws_mode`) | 触发条件 | 唤醒延迟 | 特点与适用场景 |
|---|---|---|---|---|
| 1 | `local_wasm` | 浏览器成功加载 `/voice/kws/keywords.txt` 与 4 个 WASM 产物 | ~200ms | 零网络开销，适合自编译 WASM 的生产定制 |
| 2（**推荐主力**） | `server_ws` | 后端安装 `sherpa-onnx` 且 `VOICE_KWS_PROVIDER=local_sherpa` 模型目录就位 | **150～300ms** | **真·流式逐帧解码**、零编译门槛、不消耗 ASR 配额、不等待 1.1s 静音 |
| 3（零模型兜底） | `server_asr` | 未安装本地 KWS 模型 | 取决于 ASR | 修复空串/纯标点误报错与防抖冷却，仅作为无模型兜底 |

#### 8.1.1 后端配置增量（`backend/app/core/config.py` & `backend/.env.example`）
```ini
# 本地离线语音识别线程数与启动后台预热
VOICE_LOCAL_ASR_NUM_THREADS=2
VOICE_LOCAL_PRELOAD=true

# 后端实时流式关键词唤醒（WebSocket KWS）
VOICE_KWS_PROVIDER=local_sherpa        # off | local_sherpa（目录不存在时自动降级为 server_asr，不阻断启动）
VOICE_LOCAL_KWS_MODEL_DIR=             # 指向含 encoder/decoder/joiner onnx 与 tokens.txt 的目录
VOICE_LOCAL_KWS_KEYWORDS_FILE=         # 可选，留空时使用内置拼音关键词（你好小图 / 小图小图）
VOICE_LOCAL_KWS_THRESHOLD=0.25         # 唤醒触发阈值（0.1~0.9）
VOICE_LOCAL_KWS_SCORE=1.5              # 关键词加权分
```

#### 8.1.2 一次性票据与 WebSocket 实时流式协议
为避免长效 JWT 出现在 WebSocket URL 与代理日志中，采用「短效一次性票据 + WS 握手」两步鉴权：

1. **`POST /api/v1/voice/wake/ticket`**（需 `CurrentUser` JWT）：
   - 校验语音与 `server_ws` KWS 可用性（不可用返回 `503 VOICE_KWS_UNAVAILABLE`）。
   - 生成 32 字节随机 URL-safe 票据，内存中保存 `ticket -> (user_id, expires_at)`，有效期 **30 秒**，**一次性消费即销毁**；按用户限制票据申请频率。
   - 响应：`{"ticket": "...", "expires_in": 30, "sample_rate": 16000, "channels": 1, "encoding": "pcm_s16le"}`。
2. **`WS /api/v1/voice/wake/ws?ticket=...`**：
   - 握手前校验并消费 `ticket`；票据无效/过期立即以关闭码 `4401` 拒绝。
   - **单用户并发保护**：每用户最多保留 1 条活跃唤醒 WS 连接（同一用户新建连接时优雅关闭旧连接 `4409`）；超过 **30 分钟无消息**自动关闭释放 `KeywordSpotter` 流句柄；所有音频帧仅内存处理不落盘。
   - **客户端 → 服务端（Binary Frame）**：16kHz 单声道 16-bit signed little-endian PCM 原始帧（推荐每帧 100ms = 1600 samples = 3200 bytes；单帧上限 64 KB，超限关闭）。
   - **客户端 → 服务端（Text Frame）**：`{"type": "reset"}`（唤醒完成或播报结束后清空流状态）、`{"type": "ping"}`。
   - **服务端 → 客户端（Text Frame）**：
     - 连接就绪：`{"type": "ready", "wake_words": ["你好小图", "小图小图"]}`
     - 命中唤醒词：`{"type": "wake", "keyword": "你好小图"}`（服务端随即自动 `reset_stream` 防止连续重复触发）
     - 心跳响应：`{"type": "pong"}`
     - 可恢复错误：`{"type": "error", "code": "...", "message": "..."}`
3. **`GET /api/v1/voice/config` 增量字段（向后兼容）**：
   - 保留原有 `enabled`、`asr_available`、`tts_mode`、`wake_words`、`max_audio_bytes`。
   - 新增 `kws_mode`: `"server_ws" | "server_asr"`（前端检测到本地 WASM 时优先使用 `"local_wasm"`）。
   - 新增 `asr_provider`: `"local_sherpa" | "openai"`。

#### 8.1.3 代理与开发服务器 WebSocket 透传
- `frontend/vite.config.ts`：`/api` 代理配置补充 `ws: true`，确保本地 `npm run dev` 直通后端 WebSocket。
- `deploy/nginx.conf`：在 `location /api/` 之前新增 `location = /api/v1/voice/wake/ws`，设置 `proxy_http_version 1.1`、`proxy_set_header Upgrade $http_upgrade`、`proxy_set_header Connection "upgrade"`、`proxy_read_timeout 1800s`，不破坏普通 SSE 接口的 `Connection ""` 长连接行为。

### 8.2 极速稳定转写与一键本地模型脚本

1. **云端客户端连接池复用（`backend/app/services/voice_service.py`）**：
   - `OpenAICompatibleASRProvider` 与 `OpenAICompatibleTTSProvider` 改为懒创建并长期复用同一个 `AsyncOpenAI` 实例（复用底层 `httpx.AsyncClient` HTTP/2 & TLS 连接池），提供 `async def aclose()` 并在 FastAPI `lifespan` 退出阶段统一关闭。
2. **本地离线识别加速与后台预热（`backend/app/services/local_sherpa_asr.py` & `local_sherpa_kws.py`）**：
   - `LocalSherpaASRProvider` 支持 `num_threads`（默认 `2`）与后台预热方法 `preload()`；应用启动时若 `VOICE_LOCAL_PRELOAD=true` 且模型文件就位，在后台线程预加载识别器与唤醒器，消除首轮冷启动等待。
   - **实测目标**：本地 CPU 上 `sherpa-onnx` SenseVoice INT8 单句转写稳定在 **~200～450ms**，彻底告别云端 2～13s 排队抖动。
3. **幂等模型准备脚本（`backend/scripts/setup_local_voice.py`）**：
   - 提供跨平台（Windows/Linux）纯标准库脚本，一键下载并解压：
     - KWS：`sherpa-onnx-kws-zipformer-wenetspeech-3.3M-2024-01-01` → `storage/voice_models/kws/`（并自动生成含 `你好小图`、`小图小图` 拼音规则的 `keywords.txt`）；
     - ASR：`sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17` → `storage/voice_models/sense-voice/`。
   - 支持 `--only kws|asr|all`、`--mirror`（支持国内镜像或自定义 base URL）与已存在跳过（幂等），完成后打印可直接粘贴到 `backend/.env` 的配置片段（绝不修改提交的模板或写入任何密钥）。

### 8.3 待命静默防误报与流畅指令承接（前端状态机升级）

1. **彻底消除待命态噪声误报错（`frontend/src/lib/voice/assistant.ts`）**：
   - 定义纯函数 `normalizeSpokenIntent(text)`：去除首尾与纯标点符号（`[\s，,。.!！?？、：:;；…·~～\-]+`），若清理后为空串，则判定为**无效噪声**。
   - **`STANDBY` 态铁律**：
     - 识别结果为空、纯标点或单字无意义语气词（`嗯/啊/哦/呃/唉`）时**静默丢弃并继续待命**，绝不写入 `view.error`！
     - 仅真正阻断运行的故障（麦克风权限被拒、后端不可用、认证/余额致命错误、WS 连续重连失败）才提示错误。
   - **`LISTENING`（唤醒后自动收音）态铁律**：
     - 唤醒成功后若 8 秒内未开口说话，优雅淡出唤醒光效回落 `STANDBY`，**不弹红色错误**；
     - 唤醒后检测到人声、停顿 `1.0s` 后自动切入 `RECOGNIZING` 转写；
     - 识别文本若为取消口令（如 `取消/算了/没事了/不用了/关闭`），清空草稿并柔和回落 `STANDBY`；
     - 识别到有效指令后，立即写入工作台输入框并自动触发提问（监控页则携带当前设备无缝跳转工作台提问）。
   - **`server_ws` 实时流式唤醒流转**：
     - `STANDBY` 态打开 `WakeSocketClient`（自动携带一次性票据连接 `/api/v1/voice/wake/ws`，支持指数退避重连，最多 3 次，全部失败后自动平滑降级为 `server_asr` 并在状态文案标注）。
     - `AudioWorklet` 在 `STANDBY` 态按 ~100ms 窗口将重采样后的 16kHz Int16 PCM 实时推给 WS（静音底噪极低时仍持续轻推或带 300ms 尾窗以保流式解码器上下文连续）。
     - 收到服务端 `{"type": "wake", "keyword": "..."}` 瞬间：
       1. 立即播放双音“叮”提示音；
       2. 立即进入 `LISTENING` 态（**`justWoke: true` 触发全屏边缘光效脉冲**），切换 `VoiceCapture` 为 `vad` 指令收音模式（并将唤醒瞬间后紧接的音频完整纳入，避免吞掉连说指令的首字！）；
       3. 向 WS 发送 `{"type": "reset"}` 并暂挂 WS 推流直到回到 `STANDBY`（防止用户说指令或播报时重复唤醒）。
   - **唤醒词别名扩展**：在 `wakeWord.ts` 中补充常见中文同音/断句变体（`你好小土`、`你好小杜`、`你好小头`、`小图` 独立匹配前导），提升 `server_asr` 降级模式命中率；同时在 `server_asr` 降级待命态加入 1.5s 最小提交间隔防 429 刷屏。

### 8.4 类“小爱同学”全屏边缘唤醒感知与柔光交互浮岛（`VoiceOverlay.tsx`）

参考主流智能语音助手（如澎湃 OS / 超级小爱）的全局感知范式，同时保持 TuAgent 冷白精密工业克制感，新增独立视图组件 `frontend/src/components/VoiceOverlay.tsx`（由工作台与监控页复用）：

1. **触发边界（宁缺毋滥，不打扰常规运维）**：
   - `OFF` / `STANDBY`（未唤醒）：**不显示全屏边缘光效与悬浮岛**；仅在 `VoiceControl` 控制条上展示精致的「待命中 · 实时唤醒」状态胶囊与微型跳动光点。
   - `LISTENING` / `RECOGNIZING` / `THINKING` / `RECOGNIZING_STOP` / `SPEAKING` / `FOLLOW_UP`（已唤醒 / 语音交互激活态）：展示全屏边缘光效 + 底部柔光玻璃悬浮岛。
2. **三层视觉组成**：
   - **层 1 · 全屏四周流动渐变光带（Ambient Edge Glow）**：
     - 固定铺满视口（`position: fixed; inset: 0; pointer-events: none; z-index: 40; overflow: hidden;`），使用多层柔光内阴影（`inset box-shadow`）与四周极光渐变光晕边带，仅作用于视口最外侧 ~18～28px 软羽化区域，**中心业务内容 100% 清晰无遮挡、鼠标点击与滚动完全穿透**。
     - 唤醒瞬间（进入 `LISTENING`）触发一次 `420ms` 的亮边扩张脉冲（`data-wake-pulse`），随后维持随麦克风 `level` 轻微呼吸的流动光效。
   - **层 2 · 底部柔光玻璃悬浮岛（Frosted Glass Floating Dock）**：
     - 位于屏幕底部居中（`position: fixed; left: 50%; bottom: 20px; transform: translateX(-50%); z-index: 45;`），半透明冷白毛玻璃底（`backdrop-filter: blur(18px) saturate(160%)`、微妙高光描边与柔和投影），宽度自适应且移动端不超过 `calc(100vw - 24px)`。
     - 内容结构：**动态光球 + 主状态/实时转写字幕 + 5 柱微型声波电平条 + 快捷动作按钮**（`LISTENING` 显示「发送/结束」「取消」；`SPEAKING` 显示「停止播报」；`FOLLOW_UP` 显示「结束追问」）。
   - **层 3 · 动态呼吸光球（Voice Orb）**：
     - 直径 34px 的多色流光球体，绑定 CSS 自定义属性 `--voice-level`（0～1）实时驱动缩放与外发光强度，并按状态切换主题色与动效节奏：
       - **`LISTENING`（聆听指令）**：极光青蓝 → 电光蓝（高频声动呼吸，提示“我在听，请说指令…”）；
       - **`RECOGNIZING` / `THINKING`（识别 / 分析）**：电光蓝 → 靛紫（匀速流光旋转，边带收窄柔和）；
       - **`SPEAKING`（语音播报）**：翡翠青 → 天蓝（舒缓波浪呼吸）；
       - **`FOLLOW_UP`（8s 追问窗）**：柔和浅青微光（低亮度提醒“可直接继续追问”，超时平滑淡出）。
3. **无障碍与响应式红线**：
   - `@media (prefers-reduced-motion: reduce)` 下关闭旋转与跳动动画，保留清晰静态彩色光边与状态浮岛；
   - `1280px` 桌面端与 `390px` 移动端均保证 `scrollWidth <= innerWidth` 零横向溢出，浮岛不阻挡关键停止/发送交互。

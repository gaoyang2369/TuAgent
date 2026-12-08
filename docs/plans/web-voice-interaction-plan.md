# TuAgent v5.1 Web 内嵌语音唤醒与交互实施计划

> **关联技术规范**：[v5.1 Web 内嵌语音唤醒与交互技术规范](../architecture/web-voice-interaction-spec.md)
>
> **关联决策记录**：[ADR-013](../product/product-decisions.md#adr-013v51-web-内嵌语音唤醒与交互引擎端侧离线唤醒--高性价比可插拔-asrtts)
>
> **执行前提**：须在 **v5.0 三角色权限体系（Stage P1～P3）全部验收并提交之后**，再开启独立新 Session 实施本计划（Stage V1 → Stage V2）。

---

## 阶段总览

| 阶段 | 目标 | 核心改动范围 | 状态 |
|---|---|---|---|
| **Stage V1** | 后端可插拔 `VoiceService`（OpenAI 兼容 ASR/TTS）、口播摘要净化器、工业热词纠偏与限流接口 | `backend/app/core/config.py`、`backend/app/services/voice_service.py`、`speech_sanitizer.py`、`api/v1/voice.py`、`api/v1/router.py`、`backend/.env.example`、`backend/tests/test_voice.py` | ✅ 已验收 |
| **Stage V2** | 前端四态语音引擎（VAD + 双策略唤醒词 + 拾音自动提交 + 播报/追问/打断）、工作台/监控页接入与全链路验收 | `frontend/package.json`、`frontend/src/api/voice.ts`、`lib/voice/*`、`components/VoiceControl.tsx`、`pages/WorkspacePage.tsx`、`MonitorPage.tsx`、单测与 E2E | ✅ 已验收 |
| **Stage V2.1** | 实机联调修复：上游错误日志与精准中文诊断提示、真实采样率 16kHz 重采样、`manual`/`vad` 静音策略与按住说话竞态修复、唤醒词近音容错及可选本地 `sherpa-onnx` ASR 提供方 | `backend/app/core/config.py`、`backend/app/services/voice_service.py`、`frontend/src/lib/voice/recorder.ts`、`wakeWord.ts`、`assistant.ts`、`components/VoiceControl.tsx`、对应单测与文档 | ✅ 已验收 |
| **Stage V3（v5.2）** | 实时流式关键词唤醒（WebSocket KWS）、本地离线极速转写与连接池优化、待命静音防误报、类“小爱同学”全屏边缘流动光效 + 柔光玻璃悬浮岛 + 动态呼吸光球 | `backend/app/services/local_sherpa_kws.py`、`local_sherpa_asr.py`、`voice_service.py`、`api/v1/voice.py`、`scripts/setup_local_voice.py`、`deploy/nginx.conf`、`frontend/vite.config.ts`、`frontend/src/lib/voice/*`、`components/VoiceOverlay.tsx`、`VoiceControl.tsx`、`voice-overlay.css`、单测与 E2E | ✅ V3.1、V3.2 已验收 |
| **v5.2.1** | 单入口语音待命、纯输入四态与服务端 TTS 开关 | 工作台、监控页、语音状态机、配置契约 | 已验收，见下方验收记录 |

### v5.2.1 单入口语音输入

- [x] 两页共用待命开关和 Alt+V，浮岛仅服务于收音和识别；提交与 SSE 生命周期解耦。
- [x] WS 直连、唤醒词残留剥离、空后缀继续收音；保留 server_asr 下的 WASM 兼容路径和断线降级。
- [x] 移除 Web 端语音合成与自动追问，保留双音提示和默认关闭的后端 TTS 扩展。[验收记录](../evidence/v5.1-web-voice/web-voice-interaction-verification.md#v521-单入口语音输入)

> **未来可选扩展（Stage V4，按需单开）**：`companion/` Windows 本地常驻唤醒伴侣（系统托盘离线监听唤醒词 + `127.0.0.1` 通知已开页面或自动拉起浏览器）。当前 v5.2 聚焦 Web 内嵌极致体验，暂不实施桌面伴侣。

---

## Stage V3（v5.2）：实时流式唤醒、本地极速转写与类小爱全屏唤醒感知

> **关联规范**：[技术规范第 8 节](../architecture/web-voice-interaction-spec.md#8-v52-实时流式关键词唤醒极速本地推理与全屏唤醒感知stage-v3) · [ADR-014](../product/product-decisions.md#adr-014v52-实时流式关键词唤醒websocket-kws本地极速转写与类小爱全屏边缘唤醒感知)

### V3.1 后端实时流式 KWS、连接池复用与一键模型脚本
- [x] **后端配置与连接池优化（`backend/app/core/config.py`、`voice_service.py`、`main.py`、`backend/.env.example`）**：
  - 新增 `VOICE_LOCAL_ASR_NUM_THREADS`、`VOICE_LOCAL_PRELOAD`、`VOICE_KWS_PROVIDER`（`off | local_sherpa`）、`VOICE_LOCAL_KWS_MODEL_DIR`、`VOICE_LOCAL_KWS_KEYWORDS_FILE`、`VOICE_LOCAL_KWS_THRESHOLD`、`VOICE_LOCAL_KWS_SCORE`。
  - `OpenAICompatibleASRProvider` 与 `OpenAICompatibleTTSProvider` 改为复用持久化 `AsyncOpenAI` 客户端，在应用 `lifespan` 关闭时调用 `aclose()`。
  - `LocalSherpaASRProvider` 支持 `num_threads` 与非阻塞后台预热（`preload()`）。
- [x] **后端流式 KWS 引擎（`backend/app/services/local_sherpa_kws.py`）**：
  - 封装 `LocalSherpaKWSProvider`（懒导入 `sherpa_onnx`，零强制依赖），从目录加载 `encoder/decoder/joiner` ONNX 与 `tokens.txt`，未指定自定义文件时自动写入/构造默认拼音关键词（`你好小图`、`小图小图`）。
  - 提供独立 session/stream 接口：`accept_pcm16(chunk: bytes) -> str | None`、`reset()`、`close()`，命中唤醒词立即返回显示名并重置流防止连发。
- [x] **一次性票据与 WebSocket 端点（`backend/app/api/v1/voice.py`、`deploy/nginx.conf`、`frontend/vite.config.ts`）**：
  - `GET /api/v1/voice/config` 增量返回 `kws_mode`（`server_ws | server_asr`）与 `asr_provider`（`local_sherpa | openai`）。
  - 新增 `POST /api/v1/voice/wake/ticket`（JWT 鉴权，30s 一次性内存票据，消费即删）。
  - 新增 `WS /api/v1/voice/wake/ws?ticket=...`（无效票据 `4401`、单用户仅允许 1 条活跃连接且新连顶替旧连 `4409`、单帧大小校验、30 分钟空闲超时清理、音频仅内存处理不落盘）。
  - 更新 `frontend/vite.config.ts`（`/api` 启用 `ws: true`）与 `deploy/nginx.conf`（新增 `location = /api/v1/voice/wake/ws` WebSocket 升级块）。
- [x] **一键本地模型脚本（`backend/scripts/setup_local_voice.py`）**：
  - 支持幂等拉取 KWS 3.3M 与 SenseVoice INT8 模型到 `storage/voice_models/`（受 `.gitignore` 保护），自动生成 `keywords.txt` 并输出 `.env` 配置指引。
- [x] **后端回归测试（`backend/tests/test_voice.py`）**：
  - 覆盖 `/voice/config` 新增字段、票据签发/一次性消费/过期/无效拒绝、WS 握手 `4401` / 同用户顶替 `4409` / 流式音频推送命中 `wake` 与 `reset`、连接池复用与关闭、以及 KWS 未配置时自动降级 `server_asr`。

### V3.2 前端流式唤醒客户端、待命静音防误报与类小爱全屏唤醒感知
- [x] **WebSocket 实时流式唤醒客户端（`frontend/src/lib/voice/wakeSocket.ts`、`recorder.ts`、`api/voice.ts`）**：
  - `voiceApi` 增加 `wakeTicket()`，更新 `VoiceConfig` 类型（`kws_mode`、`asr_provider`）。
  - `VoiceCapture` 新增 `stream` 采集模式（或待命帧回调）：按 ~100ms 切块重采样为 16kHz Int16 PCM 供流式 WS 发送，同时维持实时 `level` 音量回调。
  - 实现 `WakeSocketClient`：取票 → 建连 → 推送二进制 PCM 帧 → 接收 `wake` 回调 → 发送 `reset` → 断线最多 3 次指数退避重连，失败时平滑降级到 `server_asr`。
- [x] **状态机重构与待命防误报（`frontend/src/lib/voice/assistant.ts`、`wakeWord.ts`）**：
  - 接入三级唤醒优先级：`local_wasm` → `server_ws` → `server_asr`。
  - `STANDBY` 态彻底静默过滤空串、纯标点与单字无意义语气词（绝不弹红色 `voice-error`）；`server_asr` 降级待命态增加 1.5s 提交冷却防 429。
  - `server_ws` 命中 `wake` 后**零停顿瞬间唤醒**：播报双音提示音 → 触发 `wakePulse` 信号 → 无缝进入 `LISTENING` 录下用户紧接说出的指令 → 停顿 1.0s 自动转写并回填输入框/提交；支持取消口令（“取消/算了/没事了”）优雅退出，8s 未说话温柔淡出回落待命不报错。
  - `wakeWord.ts` 补充常见近音别名。
- [x] **类“小爱同学”全屏边缘流动光效 + 柔光玻璃悬浮岛 + 动态呼吸光球（`frontend/src/components/VoiceOverlay.tsx`、`VoiceControl.tsx`、`styles.css`、`WorkspacePage.tsx`、`MonitorPage.tsx`）**：
  - 新增 `VoiceOverlay.tsx`，在 `WorkspacePage` 与 `MonitorPage` 挂载：
    - `OFF` / `STANDBY` 态完全隐藏，零视觉干扰；
    - 激活态（`LISTENING` / `RECOGNIZING` / `THINKING` / `RECOGNIZING_STOP` / `SPEAKING` / `FOLLOW_UP`）显示全屏四周流动渐变光带（`pointer-events: none`、`z-index: 40`、唤醒脉冲闪光）、底部柔光毛玻璃悬浮岛、随 `--voice-level` 实时跳动的动态呼吸光球、5 柱声波条、实时转写字幕及快捷操作按钮（结束收音/取消/停止播报/结束追问）。
  - `VoiceControl.tsx` 状态标签区分「待命中 · 本地唤醒 / 实时唤醒 / 联网识别」，展示克制待命微光点。
  - 严格兼容 `prefers-reduced-motion` 与 1280px / 390px 零横向溢出。
- [x] **单测、E2E 与视觉验收**：
  - 新增 Vitest 单测覆盖 WS 流式唤醒建连/命中/断线降级、待命空串与纯标点静默不报错、唤醒后取消口令与超时静默回落、`VoiceOverlay` 各状态可见性与交互按钮。
  - 新增 Playwright Chromium E2E 与截图验收（覆盖唤醒后全屏边缘光效 + 底部柔光浮岛在 1280px 与 390px 下的视觉效果与零横向溢出）。
  - 更新 `docs/evidence/v5.1-web-voice/web-voice-interaction-verification.md` 与 `docs/progress/current-status.md`。

### V3.3 验收标准
```powershell
python -m unittest discover -s tests -v
ruff check .
cd backend; .venv\Scripts\pytest -v; .venv\Scripts\ruff check .
cd ..\frontend; npm run typecheck; npm run lint; npm test; npm run build
```
- 全部测试、类型检查、Lint、Playwright Chromium E2E 与生产构建通过；不改动 `src/tuagent/` 核心 SDK 与只读 `dcma`；按 V3.1 → V3.2 分别做本地原子提交。

---

## Stage V2.1：实机联调问题修复与本地离线 ASR 扩展

### V2.1.1 任务拆解
- [x] **后端错误透明化与日志（`backend/app/services/voice_service.py`）**：
  - 捕获 `APIStatusError` / `APITimeoutError` / `APIError` 时记录脱敏 warning 日志（状态码、模型、服务地址，禁止记录密钥）。
  - 区分映射 `401/403`（`VOICE_ASR_AUTH_FAILED`）、`402`（`VOICE_ASR_QUOTA_EXHAUSTED`）、`429`（`RATE_LIMITED`）、超时（`504 VOICE_ASR_TIMEOUT`），TTS 同理，让前端能直接展示明确排查原因。
- [x] **可选本地离线 `sherpa-onnx` ASR 提供方（`backend/app/core/config.py`、`voice_service.py`、`backend/.env.example`）**：
  - 增加 `VOICE_ASR_PROVIDER`（`"openai" | "local_sherpa"`，默认 `"openai"`）与 `VOICE_LOCAL_ASR_MODEL_DIR`；采用懒加载 `sherpa_onnx` 与 `wave`/`array` 解析 16kHz PCM WAV（零新增强制依赖，`pyproject.toml` 保持不变），支持完全离线零费用运行。
- [x] **前端采集与交互修复（`recorder.ts`、`wakeWord.ts`、`assistant.ts`、`VoiceControl.tsx`）**：
  - `recorder.ts`：检测 `context.sampleRate`，非 `16000 Hz` 时线性重采样为 `16000 Hz`；`manual` 模式禁用静音自动截断；`vad` 模式静音阈值调至 `1.1s` 并过滤 `< 0.35s` 短噪声。
  - `wakeWord.ts`：允许句首短语气词（呃/啊/嗯/请问）及常见同音别名（你好小涂/你好小兔/小图助手等）。
  - `assistant.ts` & `VoiceControl.tsx`：修复 `OFF` 态按住说话异步初始化被松手直接关闭的竞态；`STANDBY` 模式下瞬时错误不退出待命态，仅认证/余额/不可用等致命配置错误退出待命并保留清晰报错。
- [x] **回归测试与文档更新**：
  - 后端新增 `401/402/429/timeout` 精准错误码映射与 `local_sherpa` 提供方单测（替身注入，离线可跑）。
  - 前端新增 48kHz→16kHz 重采样、`manual` 模式不早截断、`vad` 1.1s 静音阈值、同音唤醒词容错与待命瞬时错误恢复单测。
  - 更新 `docs/evidence/v5.1-web-voice/web-voice-interaction-verification.md` 与 `docs/progress/current-status.md`，执行全量测试与本地原子提交。

### V2.1.2 验收标准
```powershell
python -m unittest discover -s tests -v
ruff check .
cd backend; .venv\Scripts\pytest -v; .venv\Scripts\ruff check .
cd ..\frontend; npm run typecheck; npm run lint; npm test; npm run build
```

- [x] 浏览器交互反馈修复。补齐转写等待状态、手动空结果提示、实时麦克风电平与低音量检测、联网待命未命中短时字幕，并验证字幕到期和异步响应的处理。[验收记录](../evidence/v5.1-web-voice/web-voice-interaction-verification.md#浏览器语音反馈)

---

## Stage V1：后端语音服务、口播净化与鉴权限流接口

### V1.1 任务拆解
- [x] **配置与密钥脱敏（`backend/app/core/config.py`、`backend/.env.example`、`.env.docker.example`）**：
  - 增加 `VOICE_ENABLED`、`VOICE_API_KEY`、`VOICE_BASE_URL`、`VOICE_ASR_*`、`VOICE_TTS_*`、`VOICE_REQUESTS_PER_MINUTE_PER_USER` 配置字段。
  - 将 `voice_api_key`、`voice_asr_api_key`、`voice_tts_api_key` 全部纳入 `Settings.observation_secrets()` 脱敏清单。
- [x] **口播净化器（`backend/app/services/speech_sanitizer.py`）**：
  - 剥离 ```` ```chart ```` 块、代码块、HTML、URL 链接、Markdown 符号与表格。
  - 长报告（>260 字）自动收敛至核心结论 + “详细分析与图表已展示在屏幕上”。
  - 编写完整纯函数单测，覆盖真实六章节运行报告与含图表诊断回答。
- [x] **可插拔语音服务（`backend/app/services/voice_service.py`）**：
  - 复用 `openai.AsyncOpenAI` 实现 `OpenAICompatibleASRProvider`（默认指向 SiliconFlow `FunAudioLLM/SenseVoiceSmall`）与 `OpenAICompatibleTTSProvider`（默认 `FunAudioLLM/CosyVoice2-0.5B`）。
  - 实现轻量工业热词后处理纠偏（故障码/报警码与设备编号归一化）。
  - 复用或扩展进程内滑动窗口限流器，独立限制每用户每分钟语音调用次数；所有音频仅内存流转不落盘。
- [x] **REST 路由与测试（`backend/app/api/v1/voice.py`、`router.py`、`backend/tests/test_voice.py`）**：
  - 实现 `GET /api/v1/voice/config`、`POST /api/v1/voice/asr`、`POST /api/v1/voice/tts`。
  - 校验 `CurrentUser` JWT 鉴权、文件大小上限、MIME 白名单、未配置 Key 优雅回退与限流 `429`。
  - 同步更新 `docs/architecture/api-contract.md`。

### V1.2 验收标准
```powershell
cd backend
.venv\Scripts\pytest -v
.venv\Scripts\ruff check .
```
- 无修改 `src/tuagent/` 核心 SDK 与 `frontend/`；无新增重型 Python 依赖；本地原子提交。

---

## Stage V2：前端四态 Web 语音引擎与工作台/监控页集成

### V2.1 任务拆解
- [x] **端侧语音基础库（`frontend/src/lib/voice/`、`frontend/src/api/voice.ts`）**：
  - 接入轻量化端侧 VAD（`@ricky0123/vad-web` 或原生 Web Audio VAD 封装，确保 Vite 静态资源加载无误且构建体积受控，按需懒加载不拖慢首屏）。
  - 实现双策略 `WakeWordDetector`：
    1. 优先支持本地 `sherpa-onnx` WASM 静态模型路径检测（提供清晰的模型放置说明文档，未放置模型文件时不报错）；
    2. 无本地 WASM 模型时自动降级为“VAD 捕获短语 → `/voice/asr` 检测唤醒词前缀（支持一句话连说剥离唤醒词）”，保证零门槛开箱可用。
  - 实现音频播放器 `player.ts`：支持服务端 `audio/mpeg` 流播放、无服务端 TTS 时无缝回退浏览器 `window.speechSynthesis` 中文语音、Web Audio 合成清脆唤醒提示音、以及一键/语音打断（Barge-in）。
  - 实现纯函数口播净化 `speechText.ts` 与四态状态机 Hook `useVoiceAssistant.ts`（含 `echoCancellation`、播报期静音挂起、`350ms` 恢复防回声、8s 连续追问窗及卸载彻底释放麦克风轨道）。
- [x] **UI 组件与页面集成（`components/VoiceControl.tsx`、`pages/WorkspacePage.tsx`、`pages/MonitorPage.tsx`）**：
  - 严格延续冷白精密工业风：在工作台输入区提供「语音待命」开关按钮、按住说话（`Alt+V`）按钮、状态微胶囊、实时字幕预览与「停止播报」按钮。
  - 回答流式结束（`run_end` 且 `status="completed"`）且语音模式激活时，自动触发摘要口播；若本次提问为游客越权请求，如实播报礼貌权限提示。
  - 在 `/monitor` 顶栏接入快捷语音按钮，唤醒识别后跳转 `/workspace` 携带当前设备上下文发起提问。
  - 非 HTTPS / 拒绝麦克风权限场景提供清晰可恢复错误提示。
- [x] **单测、E2E 与证据留档**：
  - 新增前端 Vitest 单测覆盖四态状态机、唤醒词连说剥离、打断、回声锁、口播净化与资源释放。
  - 新增 Playwright 模拟语音 E2E 回归，核验 1280px / 390px 布局无横向溢出。
  - 写入验收证据 `docs/evidence/v5.1-web-voice/web-voice-interaction-verification.md`，更新 `docs/progress/current-status.md` 与本计划勾选状态。

### V2.2 验收标准
```powershell
python -m unittest discover -s tests -v
ruff check .
cd backend; .venv\Scripts\pytest -v; .venv\Scripts\ruff check .
cd ..\frontend; npm run typecheck; npm run lint; npm test; npm run build
```
- 全部测试、类型检查、Lint 与构建退出 0；执行本地原子提交。

---

## 新 Session 启动提示词（v5.0 完成后直接复用）

```text
请按 AGENTS.md 接手流程阅读 docs/progress/current-status.md、
docs/architecture/web-voice-interaction-spec.md 和 docs/plans/web-voice-interaction-plan.md，
在确认 v5.0 权限体系已验收收官的基础上，按 Stage V1 → Stage V2 的顺序推进
TuAgent v5.1 Web 内嵌语音唤醒与交互功能开发。
每个 Stage 完成后运行对应全套测试与 lint，并按规范做本地原子提交。
```

阶段结果与桌面、移动工作台截图见 [V1、V2 验收记录](../evidence/v5.1-web-voice/web-voice-interaction-verification.md)。

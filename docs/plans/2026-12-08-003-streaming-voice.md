# v5.2～5.2.1 实时唤醒与单入口实施计划

[任务进度与验收](../progress/2026-12-08-003-streaming-voice.md) · [计划索引](../progress/README.md)

前置工作见 [Web 语音与录音修复](2026-12-08-002-web-voice-interaction.md)。以 v5.2.1 单入口及 [现行规范](../architecture/2026-12-08-003-web-voice-interaction-spec.md) 为准。

## 阶段总览

| 阶段 | 目标 | 核心改动范围 |
|---|---|---|
| **Stage V3（v5.2）** | 实时流式关键词唤醒（WebSocket KWS）、本地离线极速转写与连接池优化、待命静音防误报、类“小爱同学”全屏边缘流动光效 + 柔光玻璃悬浮岛 + 动态呼吸光球 | `backend/app/services/local_sherpa_kws.py`、`local_sherpa_asr.py`、`voice_service.py`、`api/v1/voice.py`、`scripts/setup_local_voice.py`、`deploy/nginx.conf`、`frontend/vite.config.ts`、`frontend/src/lib/voice/*`、`components/VoiceOverlay.tsx`、`VoiceControl.tsx`、`voice-overlay.css`、单测与 E2E |
| **v5.2.1** | 单入口语音待命、纯输入四态与服务端 TTS 开关 | 工作台、监控页、语音状态机、配置契约 |

## Stage V3（v5.2）：实时流式唤醒、本地极速转写与类小爱全屏唤醒感知

> **关联规范**：[技术规范第 8 节](../architecture/2026-12-08-007-voice-streaming.md) · [ADR-014](../product/2026-12-08-003-adr-014-streaming-voice.md)

### V3.1 后端实时流式 KWS、连接池复用与一键模型脚本
- **后端配置与连接池优化（`backend/app/core/config.py`、`voice_service.py`、`main.py`、`backend/.env.example`）**：
  - 新增 `VOICE_LOCAL_ASR_NUM_THREADS`、`VOICE_LOCAL_PRELOAD`、`VOICE_KWS_PROVIDER`（`off | local_sherpa`）、`VOICE_LOCAL_KWS_MODEL_DIR`、`VOICE_LOCAL_KWS_KEYWORDS_FILE`、`VOICE_LOCAL_KWS_THRESHOLD`、`VOICE_LOCAL_KWS_SCORE`。
  - `OpenAICompatibleASRProvider` 与 `OpenAICompatibleTTSProvider` 改为复用持久化 `AsyncOpenAI` 客户端，在应用 `lifespan` 关闭时调用 `aclose()`。
  - `LocalSherpaASRProvider` 支持 `num_threads` 与非阻塞后台预热（`preload()`）。
- **后端流式 KWS 引擎（`backend/app/services/local_sherpa_kws.py`）**：
  - 封装 `LocalSherpaKWSProvider`（懒导入 `sherpa_onnx`，零强制依赖），从目录加载 `encoder/decoder/joiner` ONNX 与 `tokens.txt`，未指定自定义文件时自动写入/构造默认拼音关键词（`你好小图`、`小图小图`）。
  - 提供独立 session/stream 接口：`accept_pcm16(chunk: bytes) -> str | None`、`reset()`、`close()`，命中唤醒词立即返回显示名并重置流防止连发。
- **一次性票据与 WebSocket 端点（`backend/app/api/v1/voice.py`、`deploy/nginx.conf`、`frontend/vite.config.ts`）**：
  - `GET /api/v1/voice/config` 增量返回 `kws_mode`（`server_ws | server_asr`）与 `asr_provider`（`local_sherpa | openai`）。
  - 新增 `POST /api/v1/voice/wake/ticket`（JWT 鉴权，30s 一次性内存票据，消费即删）。
  - 新增 `WS /api/v1/voice/wake/ws?ticket=...`（无效票据 `4401`、单用户仅允许 1 条活跃连接且新连顶替旧连 `4409`、单帧大小校验、30 分钟空闲超时清理、音频仅内存处理不落盘）。
  - 更新 `frontend/vite.config.ts`（`/api` 启用 `ws: true`）与 `deploy/nginx.conf`（新增 `location = /api/v1/voice/wake/ws` WebSocket 升级块）。
- **一键本地模型脚本（`backend/scripts/setup_local_voice.py`）**：
  - 支持幂等拉取 KWS 3.3M 与 SenseVoice INT8 模型到 `storage/voice_models/`（受 `.gitignore` 保护），自动生成 `keywords.txt` 并输出 `.env` 配置指引。
- **后端回归测试（`backend/tests/test_voice.py`）**：
  - 覆盖 `/voice/config` 新增字段、票据签发/一次性消费/过期/无效拒绝、WS 握手 `4401` / 同用户顶替 `4409` / 流式音频推送命中 `wake` 与 `reset`、连接池复用与关闭、以及 KWS 未配置时自动降级 `server_asr`。

### V3.2 前端流式唤醒客户端、待命静音防误报与类小爱全屏唤醒感知
- **WebSocket 实时流式唤醒客户端（`frontend/src/lib/voice/wakeSocket.ts`、`recorder.ts`、`api/voice.ts`）**：
  - `voiceApi` 增加 `wakeTicket()`，更新 `VoiceConfig` 类型（`kws_mode`、`asr_provider`）。
  - `VoiceCapture` 新增 `stream` 采集模式（或待命帧回调）：按 ~100ms 切块重采样为 16kHz Int16 PCM 供流式 WS 发送，同时维持实时 `level` 音量回调。
  - 实现 `WakeSocketClient`：取票 → 建连 → 推送二进制 PCM 帧 → 接收 `wake` 回调 → 发送 `reset` → 断线最多 3 次指数退避重连，失败时平滑降级到 `server_asr`。
- **状态机重构与待命防误报（`frontend/src/lib/voice/assistant.ts`、`wakeWord.ts`）**：
  - 接入三级唤醒优先级：`local_wasm` → `server_ws` → `server_asr`。
  - `STANDBY` 态彻底静默过滤空串、纯标点与单字无意义语气词（绝不弹红色 `voice-error`）；`server_asr` 降级待命态增加 1.5s 提交冷却防 429。
  - `server_ws` 命中 `wake` 后**零停顿瞬间唤醒**：播报双音提示音 → 触发 `wakePulse` 信号 → 无缝进入 `LISTENING` 录下用户紧接说出的指令 → 停顿 1.0s 自动转写并回填输入框/提交；支持取消口令（“取消/算了/没事了”）优雅退出，8s 未说话温柔淡出回落待命不报错。
  - `wakeWord.ts` 补充常见近音别名。
- **类“小爱同学”全屏边缘流动光效 + 柔光玻璃悬浮岛 + 动态呼吸光球（`frontend/src/components/VoiceOverlay.tsx`、`VoiceControl.tsx`、`styles.css`、`WorkspacePage.tsx`、`MonitorPage.tsx`）**：
  - 新增 `VoiceOverlay.tsx`，在 `WorkspacePage` 与 `MonitorPage` 挂载：
    - `OFF` / `STANDBY` 态完全隐藏，零视觉干扰；
    - 激活态（`LISTENING` / `RECOGNIZING` / `THINKING` / `RECOGNIZING_STOP` / `SPEAKING` / `FOLLOW_UP`）显示全屏四周流动渐变光带（`pointer-events: none`、`z-index: 40`、唤醒脉冲闪光）、底部柔光毛玻璃悬浮岛、随 `--voice-level` 实时跳动的动态呼吸光球、5 柱声波条、实时转写字幕及快捷操作按钮（结束收音/取消/停止播报/结束追问）。
  - `VoiceControl.tsx` 状态标签区分「待命中 · 本地唤醒 / 实时唤醒 / 联网识别」，展示克制待命微光点。
  - 严格兼容 `prefers-reduced-motion` 与 1280px / 390px 零横向溢出。
- **单测、E2E 与视觉验收**：
  - 新增 Vitest 单测覆盖 WS 流式唤醒建连/命中/断线降级、待命空串与纯标点静默不报错、唤醒后取消口令与超时静默回落、`VoiceOverlay` 各状态可见性与交互按钮。
  - 新增 Playwright Chromium E2E 与截图验收（覆盖唤醒后全屏边缘光效 + 底部柔光浮岛在 1280px 与 390px 下的视觉效果与零横向溢出）。
  - 归档本阶段验收记录，更新对应任务并本地提交。

### V3.3 验收标准
```powershell
python -m unittest discover -s tests -v
ruff check .
cd backend; .venv\Scripts\pytest -v; .venv\Scripts\ruff check .
cd ..\frontend; npm run typecheck; npm run lint; npm test; npm run build
```
- 全部测试、类型检查、Lint、Playwright Chromium E2E 与生产构建通过；不改动 `src/tuagent/` 核心 SDK 与只读 `dcma`；按 V3.1 → V3.2 分别做本地原子提交。

## v5.2.1 单入口语音输入

- 两页共用待命开关和 Alt+V，浮岛仅服务于收音和识别；提交与 SSE 生命周期解耦。
- WS 直连、唤醒词残留剥离、空后缀继续收音；保留 server_asr 下的 WASM 兼容路径和断线降级。
- 移除 Web 端语音合成与自动追问，保留双音提示和默认关闭的后端 TTS 扩展。[验收记录](../evidence/v5.2-streaming-voice/2026-12-08-011-voice-single-input.md)

> **未来可选扩展（Stage V4，按需单开）**：`companion/` Windows 本地常驻唤醒伴侣（系统托盘离线监听唤醒词 + `127.0.0.1` 通知已开页面或自动拉起浏览器）。当前 v5.2 聚焦 Web 内嵌极致体验，暂不实施桌面伴侣。

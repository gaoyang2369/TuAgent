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

> **未来可选扩展（Stage V3，按需单开）**：`companion/` Windows 本地常驻唤醒伴侣（系统托盘离线监听唤醒词 + `127.0.0.1` 通知已开页面或自动拉起浏览器）。当前 v5.1 不实施。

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

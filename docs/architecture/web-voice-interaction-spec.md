# TuAgent v5.1 Web 内嵌语音唤醒与交互技术规范

> **关联决策**：[ADR-013](../product/product-decisions.md#adr-013v51-web-内嵌语音唤醒与交互引擎端侧离线唤醒--高性价比可插拔-asrtts)
>
> **前置基线**：v5.0 三角色权限体系与设备级数据隔离（Stage P1～P3 验收完成）
>
> **核心红线**：语音能力仅在 `backend/` 与 `frontend/` 落地，**严禁污染 `src/tuagent/` 核心 SDK**；语音触发的所有诊断/查询必须走既有 `/sessions/{id}/runs` 链路，天然继承 RBAC 与设备级权限。

---

## 1. 产品形态与交互状态机

本版本聚焦 **Web 端内嵌语音交互**（方案 B“本机桌面守护进程自动拉起浏览器”明确列为未来可选扩展，不在 v5.1 实施范围内）。

### 1.1 入口与合规性设计
- 在 `/workspace` 输入区上方及 `/monitor` 顶栏提供显式 **「语音待命」开关按钮**，旁边提供 **「按住说话 / 点击录音」单次语音按钮**（快捷键 `Alt+V`，作为高噪工业车间环境唤醒词失效时的可靠兜底）。
- **合规规避浏览器安全策略**：用户点击「语音待命」开关产生显式用户手势，一次性申请麦克风权限（`navigator.mediaDevices.getUserMedia`）并解锁浏览器 `AudioContext` 播放权限。
- **HTTPS 约束提示**：若页面运行在非 `https://` 且非 `localhost`/`127.0.0.1` 的不安全上下文中导致 `mediaDevices` 不可用，前端给出清晰中文提示（“语音功能需要 HTTPS 或本地 localhost 环境”），不静默失败。

### 1.2 语音交互状态机

```mermaid
stateDiagram-v2
    [*] --> OFF
    OFF --> STANDBY : 点击开启语音待命
    OFF --> LISTENING : 按住说话 / Alt+V
    STANDBY --> RECOGNIZING : 联网检测短句 / 本地唤醒后转写
    STANDBY --> OFF : 点击关闭语音待命
    LISTENING --> RECOGNIZING : VAD 收句 / 手动结束录音
    LISTENING --> STANDBY : 待命时取消录音
    RECOGNIZING --> LISTENING : 仅命中唤醒词，等待问题
    RECOGNIZING --> THINKING : 转写成功并提交问题
    RECOGNIZING --> STANDBY : 联网未命中 / 待命时转写为空
    RECOGNIZING --> OFF : 单次录音转写为空
    THINKING --> RECOGNIZING_STOP : 转写可能的中止指令
    RECOGNIZING_STOP --> THINKING : 本轮分析仍在进行
    THINKING --> SPEAKING : SSE 回答完成，生成口播摘要并播报
    THINKING --> STANDBY : 用户中止 / 出错（待命模式下）
    SPEAKING --> FOLLOW_UP : 播报完成（开启 8s 连续追问窗）
    SPEAKING --> LISTENING : 用户打断（Barge-in）
    FOLLOW_UP --> LISTENING : 8s 内检测到人声，免唤醒词直接追问
    FOLLOW_UP --> STANDBY : 8s 超时无语音，自动回落待命
```

关键工程保护：
1. **防回声自唤醒**：开启麦克风时强制请求 `echoCancellation: true`、`noiseSuppression: true`、`autoGainControl: true`；进入 `SPEAKING` 播报态期间自动挂起唤醒词检测，播报结束后延迟 `350ms` 再恢复拾音，杜绝扬声器回声触发误唤醒。
2. **听觉与视觉反馈**。唤醒成功时播放 Web Audio 合成的 880Hz/1100Hz 双音。待命、聆听和追问时，麦克风电平按约 100ms 的音频窗口刷新。VAD 在自适应噪声底线基础上采用最低 RMS 阈值 0.0045。提交转写即显示“识别中…”，手动录音为空时提示检查麦克风输入或靠近重试。联网待命未命中时回显最多 32 个转写字符，3 秒后清除。分析与播报分别显示状态，播报期间提供停止按钮。
3. **跨页面联动**：若用户在 `/monitor` 页面语音唤醒并说出问题，识别完成后携带转写文本与当前查看设备跳转到 `/workspace` 发起查询（遵守当前用户权限）。

---

## 2. 语音技术选型（效果与性价比综合最优）

调研对比主流开源与云端方案，针对**中文工业场景（含“F30002”“SINAMICS G120”“1# 变频电机”“直流母线过压”等中英数字混读）**确定如下可插拔组合：

| 环节 | 首选推荐方案 | 备选 / 降级方案 | 选型理由与成本分析 |
|---|---|---|---|
| **端侧 VAD**（语音活动检测） | **`@ricky0123/vad-web`**（Silero VAD ONNX Web） | 能量阈值简易 VAD（兜底） | 开源免费，模型约 2MB，在浏览器本地判断起止人声；平时环境噪声零上传、零流量费用 |
| **端侧 KWS**（中文唤醒词） | **`sherpa-onnx` WASM** + `sherpa-onnx-kws-zipformer-wenetspeech-3.3M` | **VAD 短段 + 后端 ASR 关键词校验**（未置入 WASM 模型时自动降级） | 开源免费，3.3M 极轻量模型，免训练通过 `keywords.txt` 拼音配置中文唤醒词（默认“你好小图”），纯端侧离线监听零云端开销；提供降级模式确保开发期无需手编译 WASM 也能立即可用 |
| **后端 ASR**（语音转文字） | **SiliconFlow `FunAudioLLM/SenseVoiceSmall`**（OpenAI `/audio/transcriptions` 兼容协议） | 阿里云百炼 `paraformer-v2`（每月免费 10h，超出 ¥0.288/h）或自托管 `FunASR` / `faster-whisper-server` | SenseVoiceSmall 中文及中英数字混读精度显著优于同体量 Whisper，延迟低至 ~300ms；SiliconFlow 国内直连且该模型提供免费商用额度；复用现有 `openai` 客户端，零新增重型 SDK |
| **后端 TTS**（文字转语音） | **SiliconFlow `FunAudioLLM/CosyVoice2-0.5B`**（OpenAI `/audio/speech` 兼容协议） | **零配置自动降级为浏览器原生 `window.speechSynthesis` 中文语音**；或切阿里云百炼 `cosyvoice-flash`（约 ¥0.8～1.0/万字） | CosyVoice2 中文自然度与停顿处于第一梯队，与 ASR 共用同一套 SiliconFlow API Key；经口播净化器每次仅播报 ~150 字核心结论，按 \$7.15 / 1M UTF-8 字节计，**1000 次语音问答成本仅约 ¥0.2**；未配 Key 时自动走浏览器语音，零门槛开箱即用 |

### 工业热词与后处理纠偏（ASR Domain Normalization）
工业语音识别常见同音偏差（如“F 三万零二”→`F30002`、“一号电机”→`1# 变频电机`、“G 一二零”→`G120`）。在后端 `voice_service.py` 内置轻量确定性后处理规则（正则与词表映射），在返回前端前规范化常见故障码/报警码（`F/A + 5 位数字`）与设备名称，进一步提高 Agent 一次命中率。

---

## 3. 后端架构与 API 契约增量

### 3.1 环境变量配置（`backend/app/core/config.py` 与 `.env.example`）
遵循既有 `Settings` 与脱敏密钥清单规范（将语音 API Key 纳入 `observation_secrets()`）：

```ini
# 语音服务总开关与通用 Key（可共用 SiliconFlow 一套凭据，也支持 ASR/TTS 独立覆盖）
VOICE_ENABLED=true
VOICE_API_KEY=
VOICE_BASE_URL=https://api.siliconflow.cn/v1

# ASR 独立配置（留空则回退 VOICE_API_KEY / VOICE_BASE_URL）
VOICE_ASR_API_KEY=
VOICE_ASR_BASE_URL=
VOICE_ASR_MODEL=FunAudioLLM/SenseVoiceSmall
VOICE_ASR_MAX_BYTES=10485760          # 单次录音上限 10MB（约 60s 音频）
VOICE_ASR_TIMEOUT_SECONDS=20

# TTS 独立配置（留空且无 VOICE_API_KEY 时，前端自动使用浏览器 speechSynthesis）
VOICE_TTS_API_KEY=
VOICE_TTS_BASE_URL=
VOICE_TTS_MODEL=FunAudioLLM/CosyVoice2-0.5B
VOICE_TTS_VOICE=FunAudioLLM/CosyVoice2-0.5B:alex
VOICE_TTS_MAX_CHARS=600               # 经口播净化后的最大合成字符数
VOICE_TTS_TIMEOUT_SECONDS=20

# 语音接口限流
VOICE_REQUESTS_PER_MINUTE_PER_USER=30
```

### 3.2 新增 REST 接口（`backend/app/api/v1/voice.py`）

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| `GET` | `/api/v1/voice/config` | 登录用户 | 返回前端运行所需非敏感配置：`enabled`、`asr_available`、`tts_mode`（`"server" \| "browser"`）、`wake_words`（默认 `["你好小图", "小图小图"]`）、`max_audio_bytes` |
| `POST` | `/api/v1/voice/asr` | 登录用户（所有角色均可用） | `multipart/form-data` 上传 `audio`（支持 `audio/wav`、`audio/webm`、`audio/ogg`、`audio/mpeg`），校验大小与 MIME，调用 `ASRProvider` 转写并做工业热词规范化，返回 `{"text": "...", "raw_text": "...", "duration_ms": 280}` |
| `POST` | `/api/v1/voice/tts` | 登录用户 | 请求体 `{"text": "...", "sanitize": true}`；服务端先经过 **口播净化器**（`sanitize_for_speech`），再调用 `TTSProvider` 返回 `audio/mpeg` 流；若服务端 TTS 未配置返回 `503 VOICE_TTS_UNAVAILABLE`（前端依据 `/voice/config` 直接走浏览器语音，不会盲调） |

### 3.3 口播净化器规范（`backend/app/services/speech_sanitizer.py`）
TuAgent 的回复包含大量不可朗读的视觉结构，净化器必须确定性处理：
1. **移除不可朗读区块**：完整剔除 ```` ```chart ... ``` ```` 图表 JSON 块、其他代码块、HTML 标签、Markdown 图片语法。
2. **链接与引用清洗**：将 `[文档名 p.42](http://...)` 保留为可读文本或剥离 URL；去除冗余 Markdown 符号（`#`、`**`、`` ` ``、表格分隔线 `|---|---|`）。
3. **表格与长报告收敛**：
   - 将 Markdown 表格折叠为口语提示（如“详细数据表已显示在屏幕上”），避免逐行朗读几十个单元格。
   - 若清洗后长度超过 `260` 字（典型六章节运行报告或长诊断报告），优先抽取首段核心结论（如“综合健康结论”或前 2～3 句关键判断）并追加引导句“详细分析与图表已展示在屏幕上”，确保单次播报控制在 **15～30 秒** 内且成本极低。
4. **前端同步复用**：当降级为浏览器 `speechSynthesis` 播报时，前端 `frontend/src/lib/voice/speechText.ts` 执行等价的纯函数清洗，保证两端听感一致。

### 3.4 安全、限流与权限协同
- **全部语音接口需 `CurrentUser` JWT 鉴权**，并按每用户每分钟独立限流（超限返回 `429 RATE_LIMITED` + `Retry-After`）。
- **不落盘用户原始语音文件**：音频仅在内存中流转，转写后立即释放，保护现场语音隐私。
- **权限零绕过**：语音仅充当自然语言输入/输出通道，真正执行查询或诊断时仍调用既有 `POST /api/v1/sessions/{id}/runs`，完全受 v5.0 的角色（`guest` / `engineer` / `admin`）与设备白名单拦截。

---

## 4. 前端模块架构（`frontend/src/lib/voice/` & `components/VoiceControl.tsx`）

```text
frontend/src/
├── api/voice.ts                     # /voice/config, /voice/asr, /voice/tts 客户端封装
├── lib/voice/
│   ├── types.ts                     # VoiceState, WakeWordDetector, AudioCapture 等接口
│   ├── wakeWord.ts                  # 双策略检测器（Sherpa-ONNX WASM 适配器 + VAD 短句降级匹配器）
│   ├── recorder.ts                  # getUserMedia + AudioWorklet/MediaRecorder + 静音检测
│   ├── player.ts                    # 服务端音频流播放 & 浏览器 speechSynthesis 兜底 + 提示音 + 打断控制
│   ├── speechText.ts                # 前端等价口播文本净化纯函数（零依赖、可单测）
│   └── useVoiceAssistant.ts         # 语音状态机 React Hook 与路由卸载清理
└── components/
    └── VoiceControl.tsx             # 冷白精密风语音待命开关、按住说话按钮、状态呼吸胶囊与字幕气泡
```

### 4.1 唤醒词处理细节
- 支持用户说 **“你好小图”** 单独唤醒（听到“叮”后再说问题），也支持 **“你好小图，查一下 3 号电机最近一小时有没有故障”** 一句话连说（命中唤醒词前缀后自动剥离前缀、直接把后半句作为问题提交，无需二次等待！）。
- 支持唤醒词后在输入框预览转写结果并自动发送；若当前有正在进行的 Agent 运行，可语音说“停止”或点击按钮触发中断。

---

## 5. 回归测试与验收矩阵

1. **后端单测（`backend/tests/test_voice.py`）**：
   - `/voice/config` 未配置 Key 时正确返回 `tts_mode="browser"`；配置 Key 后返回 `tts_mode="server"`。
   - `/voice/asr` 鉴权、文件大小超限 `400`、非法 MIME 拒绝、限流 `429`、模拟 OpenAI 客户端成功转写与工业热词纠偏（`F三万零二` → `F30002`）。
   - `speech_sanitizer` 单测：正确剥离 ```` ```chart ```` JSON、代码块、Markdown 表格、URL 链接，并将 1500 字六章节报告收敛至 ≤260 字核心结论。
   - 语音 Key 纳入 `observation_secrets()` 脱敏校验。
2. **前端单测（Vitest）**：
   - 状态机转换测试（`OFF → STANDBY → RECOGNIZING → LISTENING → RECOGNIZING → THINKING → SPEAKING → FOLLOW_UP → STANDBY`）、打断测试（Barge-in）、一句话连说剥离唤醒词前缀测试、`speechText` 清洗测试、非 HTTPS 环境友好提示、页面切换/卸载释放麦克风流 (`MediaStreamTrack.stop()`)。
3. **E2E 与视觉验收**：
   - 模拟 `/voice/config` 与 `/voice/asr` 验证工作台开启语音开关、按住说话提交问答、播报停止按钮以及 1280px / 390px 布局无挤压溢出。

## 6. v5.1 启用与本地唤醒模型部署

1. 在后端的私有配置中设置 `VOICE_ENABLED=true` 和 `VOICE_API_KEY`，或单独设置 ASR 的 Key、地址与模型。重启后端，通过 HTTPS 或 localhost 打开工作台。仅配置 ASR 时，浏览器使用系统中文语音播报。
2. 点击「语音待命」并允许麦克风。界面显示「联网识别」时，本地 Web Audio VAD 先切出有声短句，再将短句交给 ASR 匹配唤醒词。按住说话或使用 Alt+V 可以直接提问。采集使用 16 kHz 单声道 PCM，按录音时长及服务端字节上限切段。字幕在每段转写返回时更新。
3. 如需离线判断唤醒词，使用同一版本的 sherpa-onnx KWS 构建产物。将 wenetspeech 3.3M 模型的 encoder、decoder、joiner 和 tokens.txt 放入上游 `wasm/kws/assets/`，按上游脚本构建后，从 `build-wasm-simd-kws/install/bin/wasm/` 取出下列四个文件。[上游模型准备说明](https://github.com/k2-fsa/sherpa-onnx/blob/master/wasm/kws/assets/README.md) · [上游构建脚本](https://github.com/k2-fsa/sherpa-onnx/blob/master/build-wasm-simd-kws.sh)
4. 将四个文件与 UTF-8 编码的 `keywords.txt` 一起放到 `frontend/public/voice/kws/` 后构建前端，或在同源静态服务器的 `/voice/kws/` 提供它们。WASM 的媒体类型为 `application/wasm`。站点应实际返回文件内容，SPA 首页无法用于加载模型。

```text
keywords.txt
sherpa-onnx-kws.js
sherpa-onnx-wasm-kws-main.js
sherpa-onnx-wasm-kws-main.wasm
sherpa-onnx-wasm-kws-main.data
```

`keywords.txt` 每行包含模型使用的带声调拼音 token 和显示词。默认两组唤醒词及本地播报停止口令可写为以下三行。

```text
n ǐ h ǎo x iǎo t ú @你好小图
x iǎo t ú x iǎo t ú @小图小图
t íng zh ǐ b ō b ào @停止播报
```

开启后显示「本地唤醒」表示 Worker 已创建关键词识别器。待命时仅命中唤醒词的短句进入 ASR。播报期间只处理本地停止口令，按钮和 Alt+V 也可打断。没有本地模型时，播报期间暂停拾音，可用按钮打断。播报结束后间隔 350 毫秒再开启 8 秒追问，单次模式超时释放麦克风，待命模式超时恢复唤醒检测。

---

## 7. v5.1.1 实机联调问题根因与修复规范（Stage V2.1）

2026-12-08 本机真实环境联调发现两类现象（按住说话报“语音识别失败”、关键词唤醒未生效），经上游探针与音频链路复审确认 4 项根因并冻结修复规范：

1. **上游状态码透传与日志可观测性（`backend/app/services/voice_service.py`）**：
   - 实测硅基流动托管 `FunAudioLLM/SenseVoiceSmall` 虽标为免费，但账户余额为 0 时网关返回 `HTTP 402 (code=30001, account balance is insufficient)`；此前 `VoiceService` 捕获 `APIError` 后未记录日志且全部笼统映射为 `502 语音识别失败，请重试`。
   - **修复要求**：记录脱敏后的结构化 warning 日志（含 `status_code`、`provider`、`model`，不含任何密钥）；细化前端可读中文错误提示：
     - `401` / `403` → `502 VOICE_ASR_AUTH_FAILED`（“语音服务认证失败，请检查后端语音 API Key 配置”）
     - `402` → `502 VOICE_ASR_QUOTA_EXHAUSTED`（“语音服务账户余额不足或免费额度不可用，请检查余额或更换语音提供方”）
     - `429` → `429 RATE_LIMITED`（“上游语音服务请求过于频繁，请稍后重试”）
     - 超时/网络错误 → `504 VOICE_ASR_TIMEOUT`（“语音识别超时，请重试”）
     - TTS 同理记录脱敏日志并细化错误码。
2. **采集端真实采样率重采样（`frontend/src/lib/voice/recorder.ts`）**：
   - 部分 Windows 驱动或浏览器会忽略 `new AudioContext({ sampleRate: 16000 })` 而维持 `48000 / 44100 Hz`，此前 `wav()` 硬编码 `16000 Hz` 会导致音频被慢放至无法识别。
   - **修复要求**：读取实际 `context.sampleRate`，若与 `16000` 不同则线性重采样至 `16000 Hz` 后再送入 `wav()` 与 KWS Worker；`limit` 与静音计数按实际采样率计算。
3. **录音模式与静音截断策略修正（`recorder.ts`、`VoiceControl.tsx`、`assistant.ts`）**：
   - `manual`（按住说话 / 点击录音）模式下**禁止静音早截断**，仅在松手、点击「结束录音」或达到时长上限时提交。
   - `vad`（待命 / 追问）模式将静音结束阈值由 `0.65s` 调整为 `1.1s`，并丢弃 `< 0.35s` 的极短环境瞬态噪声，避免截断中文停顿与浪费上游配额。
   - 「按住说话」按钮点击/长按语义：从 `OFF` 状态首次启动麦克风若处于异步初始化中（`opening`），提示“正在准备麦克风”并自动进入录音态，避免用户短按或初始化期间松手直接静默关闭。
   - `STANDBY` 模式下遇到可恢复的瞬时错误（如网络抖动/超时/空识别）保留待命状态并显示非致命提示，仅在配置/认证/余额错误（`VOICE_ASR_UNAVAILABLE` / `VOICE_ASR_AUTH_FAILED` / `VOICE_ASR_QUOTA_EXHAUSTED`）或拒绝麦克风权限时退出待命。
4. **中文唤醒词容错匹配（`frontend/src/lib/voice/wakeWord.ts`）**：
   - 允许句首存在短语气词（如“呃/啊/嗯/请问”），并在匹配唤醒词时支持内置/可配置的常见中文同音近音词（如 `你好小图` 兼容 `你好小涂`、`你好小兔`、`你好小途`；`小图小图` 兼容 `小涂小涂`、`小图助手`），命中后剥离至唤醒词结束并返回后续提问文本。
5. **可选离线本地 ASR 兜底（`backend/app/services/voice_service.py`）**：
   - 新增可选配置 `VOICE_ASR_PROVIDER=openai|local_sherpa`（默认 `openai`）与 `VOICE_LOCAL_ASR_MODEL_DIR`；采用懒导入 `sherpa_onnx`，不写入强制基础依赖。部署者若不想依赖云端账户余额，只需在后端虚拟环境安装 `sherpa-onnx` 并将 `VOICE_LOCAL_ASR_MODEL_DIR` 指向包含 `model.int8.onnx` 和 `tokens.txt` 的解压目录。重启后端后，首次有效 WAV 请求加载模型，后续请求复用识别器。CPU 推理耗时取决于设备和录音时长。

### 7.1 启用服务端离线识别

在后端虚拟环境按需安装 `sherpa-onnx`，下载并解压官方 SenseVoice INT8 模型。在后端私有配置中设置以下两项后重启服务。Docker 部署须将模型放在后端容器可读取的目录，变量取容器内路径。[SenseVoice 官方模型与测试录音](https://k2-fsa.github.io/sherpa/onnx/sense-voice/pretrained.html)

```ini
VOICE_ASR_PROVIDER=local_sherpa
VOICE_LOCAL_ASR_MODEL_DIR=/path/to/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17
```

登录后通过 `GET /api/v1/voice/config` 的 `asr_available` 检查软件包和模型文件是否就位。浏览器展示的「联网识别」表示它将有声短句提交给 TuAgent 后端。在上述配置下，转写由后端 CPU 执行。TTS 独立配置，语音通用 Key 和 TTS Key 均为空时走浏览器播报。

---

## 8. v5.2 实时流式关键词唤醒、极速本地推理与全屏唤醒感知（Stage V3）

> **关联决策**：[ADR-014](../product/product-decisions.md#adr-014v52-实时流式关键词唤醒websocket-kws本地极速转写与类小爱全屏边缘唤醒感知)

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

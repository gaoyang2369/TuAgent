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

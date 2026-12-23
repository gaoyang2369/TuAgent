# 7. v5.1.1 实机联调问题根因与修复规范（Stage V2.1）

> 本文保留该阶段的技术设计。当前交互与配置见 [语音规范](2026-12-08-003-web-voice-interaction-spec.md)。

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

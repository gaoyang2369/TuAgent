# TuAgent Web 内嵌语音唤醒与交互技术规范

> **当前版本**：v5.2.1。第 1～6 节描述现行交互、接口和部署。[第 7 节](2026-12-08-006-voice-recording.md) 与 [第 8 节](2026-12-08-007-voice-streaming.md)保留 v5.1.1～v5.2 的阶段设计，涉及播报、入口及唤醒顺序的旧约定以第 1 节和 [ADR-014 修订](../product/2026-12-08-003-adr-014-streaming-voice.md) 为准。
>
> **关联决策**：[ADR-013](../product/2026-12-08-002-adr-013-web-voice.md)
>
> **前置基线**：v5.0 三角色权限体系与设备级数据隔离（Stage P1～P3 验收完成）
>
> **核心红线**：语音能力仅在 `backend/` 与 `frontend/` 落地，**严禁污染 `src/tuagent/` 核心 SDK**；语音触发的所有诊断/查询必须走既有 `/sessions/{id}/runs` 链路，天然继承 RBAC 与设备级权限。

---

## 1. 产品形态与交互状态机（v5.2.1）

工作台输入区和监控页共用「语音待命」开关。首次使用需在 HTTPS 或 localhost 下授权麦克风。开启时显示待命模式与实时输入电平；再次点击关闭，释放麦克风、WS、识别请求和定时器。监控页识别的问题随当前设备转入工作台，沿原有权限校验和会话提交入口处理。

| 所在状态 | 事件 | 结果 |
|---|---|---|
| OFF | 打开开关 / Alt+V | 打开开关进入 STANDBY；快捷键完成麦克风初始化后直接进入 LISTENING |
| STANDBY | 命中唤醒词 / Alt+V | 唤醒命中播放 880/1100 Hz 双音并自动收音；快捷键跳过唤醒词，手动结束 |
| LISTENING | 自动收音停顿 1 秒 / Alt+V / 点击结束 | 进入 RECOGNIZING；手动收音中保留句内停顿 |
| RECOGNIZING | 有效指令 | 回填并触发会话提交，立即回到 STANDBY；Agent 运行与停止由原有会话控件管理 |
| RECOGNIZING | 仅有唤醒词 | 重新进入 LISTENING 等待下一句；收音中携带的唤醒前缀也经 `wakeQuestion()` 剥离 |
| LISTENING / RECOGNIZING | 取消 | 清除本次输入并回到 STANDBY；迟到的转写响应丢弃 |
| LISTENING | 唤醒后 8 秒未开口 | 安静回落 STANDBY，下一轮可重新唤醒 |

- `server_ws` 直接换票、建连及发送 16 kHz PCM，无 WASM 资源探测；最多重连三次后降级到短句 ASR。配置为 `server_asr` 或旧服务未返回该字段时，先探测本地 WASM，缺失时使用带 1.5 秒冷却的短句 ASR。
- OFF、STANDBY 隐藏全屏光效。LISTENING、RECOGNIZING 显示动态边缘、光球与五柱声波；收音时可结束或取消，转写时可取消。减少动态效果设置保留静态边缘。提交后恢复待命，回答沿 SSE 展示。
- TTS 是后端可选扩展。默认 `VOICE_TTS_ENABLED=false`，`tts_mode="disabled"`。同时开启语音总开关、TTS 开关并配置合成凭据才会公布 `tts_mode="server"`。Web 客户端仅使用 ASR 与唤醒接口。

---

## 2. 语音技术选型（效果与性价比综合最优）

调研对比主流开源与云端方案，针对**中文工业场景（含“F30002”“SINAMICS G120”“1# 变频电机”“直流母线过压”等中英数字混读）**确定如下可插拔组合：

| 环节 | 首选推荐方案 | 备选 / 降级方案 | 选型理由与成本分析 |
|---|---|---|---|
| 端侧 VAD | AudioWorklet 采样、RMS 噪声底线和静音窗 | Alt+V 手动收音 | 实际采样率重采样至 16 kHz，保留句首短音频 |
| 唤醒 | 配置为 `server_ws` 时直连流式 KWS | `server_asr` 模式探测 WASM，缺失时按短句 ASR 匹配 | 两条关键词为「你好小图」「小图小图」 |
| 后端 ASR | 本地 SenseVoice INT8 或 OpenAI 兼容转写 | 按 `VOICE_ASR_PROVIDER` 配置 | 本地部署、预热和模型文件见[第 8 节](2026-12-08-007-voice-streaming.md) |
| 后端 TTS 扩展 | 显式开启后的 OpenAI 兼容合成服务 | 默认关闭 | Web 端回答由原有会话流展示 |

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

# 后端 TTS 扩展（v5.2.1 默认关闭）
VOICE_TTS_ENABLED=false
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
| `GET` | `/api/v1/voice/config` | 登录用户 | 返回前端运行所需非敏感配置：`enabled`、`asr_available`、`tts_mode`（`"server" \| "disabled"`）、`wake_words`（默认 `["你好小图", "小图小图"]`）、`max_audio_bytes` |
| `POST` | `/api/v1/voice/asr` | 登录用户（所有角色均可用） | `multipart/form-data` 上传 `audio`（支持 `audio/wav`、`audio/webm`、`audio/ogg`、`audio/mpeg`），校验大小与 MIME，调用 `ASRProvider` 转写并做工业热词规范化，返回 `{"text": "...", "raw_text": "...", "duration_ms": 280}` |
| `POST` | `/api/v1/voice/tts` | 登录用户 | 请求体 `{"text": "...", "sanitize": true}`；服务端先经过 **口播净化器**（`sanitize_for_speech`），再调用 `TTSProvider` 返回 `audio/mpeg` 流；若服务端 TTS 未配置返回 `503 VOICE_TTS_UNAVAILABLE`；Web 语音输入流程不调用此接口 |

### 3.3 口播净化器规范（`backend/app/services/speech_sanitizer.py`）
TuAgent 的回复包含大量不可朗读的视觉结构，净化器必须确定性处理：
1. **移除不可朗读区块**：完整剔除 ```` ```chart ... ``` ```` 图表 JSON 块、其他代码块、HTML 标签、Markdown 图片语法。
2. **链接与引用清洗**：将 `[文档名 p.42](http://...)` 保留为可读文本或剥离 URL；去除冗余 Markdown 符号（`#`、`**`、`` ` ``、表格分隔线 `|---|---|`）。
3. **表格与长报告收敛**：
   - 将 Markdown 表格折叠为口语提示（如“详细数据表已显示在屏幕上”），避免逐行朗读几十个单元格。
   - 若清洗后长度超过 `260` 字（典型六章节运行报告或长诊断报告），优先抽取首段核心结论（如“综合健康结论”或前 2～3 句关键判断）并追加引导句“详细分析与图表已展示在屏幕上”，确保单次播报控制在 **15～30 秒** 内且成本极低。

### 3.4 安全、限流与权限协同
- **全部语音接口需 `CurrentUser` JWT 鉴权**，并按每用户每分钟独立限流（超限返回 `429 RATE_LIMITED` + `Retry-After`）。
- **不落盘用户原始语音文件**：音频仅在内存中流转，转写后立即释放，保护现场语音隐私。
- **权限零绕过**：语音仅充当自然语言输入/输出通道，真正执行查询或诊断时仍调用既有 `POST /api/v1/sessions/{id}/runs`，完全受 v5.0 的角色（`guest` / `engineer` / `admin`）与设备白名单拦截。

---

## 4. 前端模块架构（`frontend/src/lib/voice/` & `components/VoiceControl.tsx`）

```text
frontend/src/
├── lib/voice/
│   ├── assistant.ts          # 四态输入、ASR 取消与待命恢复
│   ├── wakeSocket.ts         # 签票、推帧、退避重连及降级
│   ├── wakeWord.ts           # WASM 适配、别名匹配与唤醒前缀剥离
│   ├── recorder.ts           # 采集、电平、重采样与 VAD
│   ├── chime.ts              # 唤醒双音
│   ├── handoff.ts            # 监控页问题与设备的一次性交接
│   └── useVoiceAssistant.ts  # React 生命周期
└── components/
    ├── VoiceControl.tsx      # 单枚待命开关、状态与电平
    └── VoiceOverlay.tsx      # 收音与识别浮岛
```

### 4.1 唤醒词处理细节
- 支持用户说 **“你好小图”** 单独唤醒（听到“叮”后再说问题），也支持 **“你好小图，查一下 3 号电机最近一小时有没有故障”** 一句话连说（命中唤醒词前缀后自动剥离前缀、直接把后半句作为问题提交，无需二次等待！）。
- 支持唤醒词后在输入框预览转写结果并自动发送；运行中的会话保留原有「停止生成」控件和单运行约束。如果分析尚未结束，新的语音输入保留在草稿中，结算后可发送。

---

## 5. 回归测试与验收矩阵

1. **后端单测（`backend/tests/test_voice.py`）**：
   - `/voice/config` 默认返回 `tts_mode="disabled"`；显式开启合成且配置了凭据时返回 `tts_mode="server"`。
   - `/voice/asr` 鉴权、文件大小超限 `400`、非法 MIME 拒绝、限流 `429`、模拟 OpenAI 客户端成功转写与工业热词纠偏（`F三万零二` → `F30002`）。
   - `speech_sanitizer` 单测：正确剥离 ```` ```chart ```` JSON、代码块、Markdown 表格、URL 链接，并将 1500 字六章节报告收敛至 ≤260 字核心结论。
   - 语音 Key 纳入 `observation_secrets()` 脱敏校验。
2. **前端单测（Vitest）**：
   - 四态转换、快捷键、空转写、迟到请求、残留唤醒前缀、实时通道选择、超时及麦克风释放。
3. **E2E 与视觉验收**：
   - 工作台和监控页的单入口、监控设备交接、SSE 尚在运行时回到待命、零 TTS 调用、1280px / 390px 截图与横向溢出断言。

## 6. v5.1 启用与本地唤醒模型部署

1. 在后端的私有配置中设置 `VOICE_ENABLED=true` 和 `VOICE_API_KEY`，或单独设置 ASR 的 Key、地址与模型。重启后端，通过 HTTPS 或 localhost 打开工作台。本地离线模型与预热部署见[流式唤醒规范第 8.2 节](2026-12-08-007-voice-streaming.md)。
2. 点击「语音待命」并允许麦克风。界面显示「联网识别」时，本地 Web Audio VAD 先切出有声短句，再将短句交给 ASR 匹配唤醒词。Alt+V 可直接收音，再按一次提交。采集使用 16 kHz 单声道 PCM，按录音时长及服务端字节上限切段。字幕在每段转写返回时更新。
3. 如需离线判断唤醒词，使用同一版本的 sherpa-onnx KWS 构建产物。将 wenetspeech 3.3M 模型的 encoder、decoder、joiner 和 tokens.txt 放入上游 `wasm/kws/assets/`，按上游脚本构建后，从 `build-wasm-simd-kws/install/bin/wasm/` 取出下列四个文件。[上游模型准备说明](https://github.com/k2-fsa/sherpa-onnx/blob/master/wasm/kws/assets/README.md) · [上游构建脚本](https://github.com/k2-fsa/sherpa-onnx/blob/master/build-wasm-simd-kws.sh)
4. 将四个文件与 UTF-8 编码的 `keywords.txt` 一起放到 `frontend/public/voice/kws/` 后构建前端，或在同源静态服务器的 `/voice/kws/` 提供它们。WASM 的媒体类型为 `application/wasm`。站点应实际返回文件内容，SPA 首页无法用于加载模型。

```text
keywords.txt
sherpa-onnx-kws.js
sherpa-onnx-wasm-kws-main.js
sherpa-onnx-wasm-kws-main.wasm
sherpa-onnx-wasm-kws-main.data
```

`keywords.txt` 每行包含模型使用的带声调拼音 token 和显示词。默认两组唤醒词如下。

```text
n ǐ h ǎo x iǎo t ú @你好小图
x iǎo t ú x iǎo t ú @小图小图
```

开启后显示「本地唤醒」表示 Worker 已创建关键词识别器。待命时仅命中唤醒词的短句进入 ASR。「实时唤醒」表示使用后端 WebSocket；此模式直接连接，跳过上述本地文件探测。

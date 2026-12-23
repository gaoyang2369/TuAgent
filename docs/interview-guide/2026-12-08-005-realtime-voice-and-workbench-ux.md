# 05 · 实时流式语音交互架构演进与企业级工作台工程

> **面试核心卖点**：这部分最能体现你的**全栈工程闭环与真实排障演进能力**。尤其是语音模块从 **v5.1（云端直连）→ v5.2（WS 流式 KWS + 本地 SenseVoice INT8）→ v5.2.1（单入口收敛）** 的完整踩坑与重构过程，以及前端面对 AI 流式输出时的安全与体验工程细节。

---

## 1. 真实踩坑复盘：为什么 v5.1 云端方案实机不可用？

在面试中被问到“做语音交互遇到过什么坑”时，直接讲这段真实的实机演进历程（有 [ADR-013](../product/2026-12-08-002-adr-013-web-voice.md)、[ADR-014](../product/2026-12-08-003-adr-014-streaming-voice.md) 与验收记录佐证）：

1. **云端免费 ASR 延迟剧烈抖动 + 缺少连接池**：v5.1 接入 SiliconFlow 托管的 `FunAudioLLM/SenseVoiceSmall`，实机连续测试响应耗时在 **`2.3s ~ 12.9s`** 之间剧烈波动；同时早期后端每次转写临时新建 `AsyncOpenAI` 客户端，没有复用 HTTP/TLS 连接池，还把上游 `402` 余额不足吞成了笼统的 `502`。
2. **非流式待命“吞掉后半句”**：未编译浏览器 WASM KWS 时，v5.1 降级为“端侧 VAD 等 1.1s 静音 → 整段上传 HTTP ASR → 等 2~13s 匹配唤醒词”。用户连着说“你好小图，查一下 3 号电机电压”时，系统在等第一段识别结果期间挂起收音，把后半句指令直接吞掉了！
3. **44.1 / 48 kHz 采样率陷阱**：Windows 浏览器经常忽略 `new AudioContext({ sampleRate: 16000 })`，底层实际按 44.1kHz 或 48kHz 采集；直接按 16kHz 写 WAV 头会让录音变成“慢放 3 倍的低沉怪声”，ASR 完全识别不出来。
4. **环境底噪误报 + 打爆限流**：待命态低阈值 VAD 把环境底噪上传后返回空串 `""` 或纯标点 `"。"`，前端在 `STANDBY` 态弹红字报错，还迅速消耗完每分钟 30 次 ASR 限流。

---

## 2. v5.2 / v5.2.1 实时流式语音架构（如何逐个根治）

代码位置：后端 [voice.py](../../backend/app/api/v1/voice.py)、[local_sherpa_kws.py](../../backend/app/services/local_sherpa_kws.py)、[local_sherpa_asr.py](../../backend/app/services/local_sherpa_asr.py)、[wake_registry.py](../../backend/app/services/wake_registry.py)、[voice_service.py](../../backend/app/services/voice_service.py)；前端 [pcm-worklet.js](../../frontend/src/lib/voice/pcm-worklet.js)、[recorder.ts](../../frontend/src/lib/voice/recorder.ts)、[wakeSocket.ts](../../frontend/src/lib/voice/wakeSocket.ts)、[assistant.ts](../../frontend/src/lib/voice/assistant.ts)、[VoiceOverlay.tsx](../../frontend/src/components/VoiceOverlay.tsx)。

```mermaid
sequenceDiagram
    participant Mic as 浏览器麦克风 (44.1/48kHz)
    participant Worklet as AudioWorklet + VoiceCapture<br/>(线性插值→16kHz + 0.3s preroll)
    participant API as FastAPI 语音层<br/>(WakeRegistry / KWS / SenseVoice)
    participant Agent as 既有 /sessions/{id}/runs<br/>(天然继承 v5.0 权限边界)

    Mic->>Worklet: 1. 用户开启「语音待命」(或 Alt+V)
    Worklet->>API: 2. POST /voice/wake/ticket (JWT 换 30s 一次性短效票据)
    Worklet->>API: 3. WS /voice/wake/ws?ticket=... (每 100ms 推 16kHz PCM16)
    Note over API: sherpa-onnx 3.3M Zipformer 流式逐帧解码<br/>(anyio.to_thread 不阻塞事件循环)
    API-->>Worklet: 4. 150~300ms 内下发 {"type":"wake","keyword":"你好小图"}
    Note over Worklet: 播放双音提示 + 弹出全屏流光浮岛<br/>保留最近 0.3s preroll 缓冲承接连说开头!
    Mic->>Worklet: 5. 用户继续说出“查询3号电机电压” (停顿 1.0s 自动结束)
    Worklet->>API: 6. POST /voice/asr (16kHz 单声道 WAV)
    Note over API: 本地预热 SenseVoice INT8 CPU 推理 (90~211ms)<br/>+ 工业词正则纠偏 + 唤醒前缀剥离
    API-->>Worklet: 7. 返回「查询 3# 变频电机电压」
    Worklet->>Agent: 8. 立即恢复待命，按常规对话流提交文本，回答以文本/图表呈现
```

### 2.1 核心工程实现细节（面试高光点）

1. **两步短效票据鉴权（为什么不把 JWT 放进 WebSocket URL？）**
   - 浏览器原生 `WebSocket` API 不能自定义 `Authorization` Header；如果直接把长期 JWT 拼在 `?token=...` 上，会被代理日志、浏览器历史记录泄露。
   - 方案：先用常规 JWT 调 `POST /api/v1/voice/wake/ticket`（独立限流，不占 ASR 额度）换取一个 **32 字节、30 秒 TTL、单次消费即毁** 的随机票据 `ticket`，再建连 `WS /api/v1/voice/wake/ws?ticket=...`。
   - **WebSocket 协议边界治理**：先 `accept()` 再校验（让浏览器能读到自定义关闭码）：无效/过期/重放关 `4401`、单用户单连接新连挤占旧连关 `4409`、30 分钟空闲回收关 `1001`、单帧超 `64 KiB` 关 `1009`、奇数字节非法 PCM16 关 `1003`；且推送侧监控 `socket.bufferedAmount >= 65536` 主动丢帧防背压积压。

2. **前端零拷贝采集、线性插值重采样与 `0.3s preroll` 防吞字**
   - `pcm-worklet.js` 在独立音频渲染线程以 1024 采样帧打包 `Float32Array`，通过 Transferable `ArrayBuffer` 零拷贝传回主线程；
   - `VoiceCapture` 读取真实 `context.sampleRate`，用线性插值 `resampleTo16k()` 精确重采样至 16kHz（彻底解决 44.1/48kHz 变慢放问题），同时过滤 `<0.35s` 短噪声；
   - **最惊艳的连说优化（`preroll` 环形缓冲）**：待命流式推帧时，前端始终在内存中维护一个最近 **`0.3s`** 的音频环形缓冲。当 WebSocket 返回唤醒命中、状态机从 `stream` 切到 `command` 时，**特意保留这 `0.3s preroll` 拼在指令音频最前面**！用户一口气说“小图小图，查询设备电压”时，指令第一个字绝不会被 WS 往返延迟吞掉；如果指令里残留了句首唤醒词，`wakeQuestion()` 会剥离最多 3 个语气词（`呃/啊/嗯/请问`）及近音别名（`你好小涂/小兔/小途...`），若只剩纯唤醒词则继续等待，不发无效请求。

3. **本地 CPU 极速推理 + 线程隔离 + 工业词纠偏**
   - **流式 KWS（`local_sherpa_kws.py`）**：加载 3.3M `sherpa-onnx-kws-zipformer-wenetspeech-3.3M`（带声调拼音关键词表 `wake_keywords.txt`），全局共享一个模型实例，每个 WS 持有一个独立 `WakeSession` 流，逐帧通过 `anyio.to_thread.run_sync` 解码，说完唤醒词 **150~300ms** 即命中；
   - **本地 ASR（`local_sherpa_asr.py`）**：`VOICE_ASR_PROVIDER=local_sherpa` 加载 `SenseVoice INT8`（CPU, `use_itn=True`, `num_threads=2`），在 FastAPI `lifespan` 启动时后台异步预热（`VoiceService.preload()`），并用 **`anyio.CapacityLimiter(1)` 串行化 CPU 推理**防止多并发把 ONNX 线程池打爆导致上下文切换雪崩。实测内存/合成音轨转写耗时仅 **`90~211ms`**（¥0 成本、零抖动）；
   - **云端兜底与连接池复用**：仍保留 OpenAI 兼容协议接入 SiliconFlow/百炼/FunASR，改用持久化复用 `AsyncOpenAI` 客户端（`lifespan` 优雅 `aclose()`），精细映射 `401/402/429/timeout` 并在日志中脱敏凭据；
   - **工业领域词纠偏（`normalize_transcript`）**：正则确定性纠正中文口语故障码和设备名（如 `"F三万零二"` → `"F30002"`、`"三号电机"` → `"3# 变频电机"`、`"G一二零"` → `"G120"`）。

4. **三级自动降级 + 单入口收敛（v5.2.1）**
   - **唤醒三级自动降级**：`local_wasm`（可选浏览器本地 WASM Worker）→ `server_ws`（主力后端流式 KWS，支持 `500ms/1s/2s` 指数退避重试 3 次）→ `server_asr`（VAD 短句 HTTP ASR 兜底，含 1.5s 冷却、静默丢弃空串/纯标点/单字语气词，绝不弹红字打扰）；
   - **v5.2.1 体验收敛**：结合工业桌面真实使用习惯，收敛为工作台与监控页共用的单一「语音待命」开关 + `Alt+V` 快捷键（4 态：`OFF | STANDBY | LISTENING | RECOGNIZING`），识别提交后立刻回到待命态；回答直接通过既有 SSE 文本/表格/交互图表展示（默认关闭 TTS，后端保留可选 `speech_sanitizer.py` 口播净化器——先剥代码块/图表 JSON、把 Markdown 表格折叠成提示语、长报告提炼核心结论 ≤180 字再播报）；
   - **跨页安全移交（`handoff.ts`）**：在 `/monitor` 语音发问时，将 `{text, source, userId}` 存入内存并以一次性 `crypto.randomUUID()` nonce 经路由 state 移交给 `/workspace`，防止浏览器刷新/后退重复提交或切账号串用户；
   - **全屏低打扰视觉反馈（`VoiceOverlay.tsx`）**：待命态零视觉占位，唤醒瞬间通过 Portal 渲染 `pointer-events: none` 四边冷色极光流光 + 音量响应呼吸光球 + 底部毛玻璃浮岛，严格遵守 `prefers-reduced-motion`。

---

## 3. 企业级前端工作台与监控面板工程亮点

### 3.1 思考过程与最终回答分流（`conversationView.ts`、`ThinkingPlanPanel.tsx`）
- **痛点**：早期版本把工具调用卡片、重试自语、过渡旁白（“我先查询一下遥测数据…”）全堆在主对话流里，最终诊断报告被淹没。
- **实现**：
  - `visibleAnswer(text, settled)` 在流式阶段抑制 `<160` 字的过渡旁白，一旦进入正式结论或长正文立即流式渲染；
  - 工具调用和 `update_plan` 进度全部投影到右侧可拖拽 `ThinkingPlanPanel`（宽度持久化，开始分析自动展开、结束 1 秒自动收起，支持手动接管）；
  - 后端只在 `update_plan` 返回合法成功的工具回执后才发 `plan_update` SSE 事件（不信任未执行的参数），旧历史缺少显式规划时自动降级为去重后的工具步骤时间线。

### 3.2 防注入受控 ECharts 解析器（`reportChart.ts`、`ReportChart.tsx`）
- **安全红线**：**绝不允许把大模型输出的任意 JSON 直接透传给 `echarts.setOption()`**（否则可能触发 ECharts rich-text 注入、HTML Tooltip XSS、恶意超大数组卡死浏览器或乱画插值伪造数据）。
- **实现**：
  - `MarkdownPre` 基于精确 AST 偏移判断 ```` ```chart ```` 围栏是否闭合：流式未闭合时渲染骨架屏，防止中途闪现 JSON 报错；
  - `parseReportChart` 限制载荷 `≤128 KB`，严格白名单校验 3 种图表（`donut ≤24` 项、`bar`/`line ≤512` 点 / `≤8` 序列 / `≤2` Y 轴 / `≤16` 警戒线），禁止标签含 `{}`（防 ECharts 富文本注入），颜色限制在 5 色冷白工业色板，强制有限数值、同轴单位归一（`degC/℃/°C → °C`），Tooltip 强制 `renderMode: "richText"` 杜绝 HTML 注入；空桶严格保持 `null` 不插值，自动扩展 Y 轴范围保证警戒 `markLine` 始终可见。

### 3.3 SSE 断连语义区分（`runs.py`、`runControl.ts`、`WorkspacePage.tsx`）
- **服务端**：`RunStream.__call__` 用 `anyio.create_task_group()` 并行监听 `listen_for_disconnect(receive)` 与发送流——哪怕模型正在思考没发分片，客户端一关页面服务端也能毫秒级感知并调用 `run.abort()`；同时结算跑在独立后台 Task + 独立 DB Session 中，确保断连后检查点与终态依然落盘。
- **前端**：严格区分**用户主动停止（调用 `/abort`）**与**网络意外 EOF（流结束但既未收到 `run_end` 也非本地取消）**——遇到意外 EOF 时前端**不发 `/abort`**，提示用户刷新确认，避免误杀服务端正在结算的合法诊断；同时 `createRunControl` 解决“用户在 `run_start` 还没回来前就点了停止或切走页面”的竞态，迟到的 `run_start` 一旦拿到 `run_id` 立刻补发 `/abort`。

### 3.4 实时监控面板 `/monitor`（`telemetry_service.py`、`useMonitorData.ts`、`monitorChart.ts`）
- **后端分层缓存**：`MetadataCache`（600s TTL）+ `OverviewSummaryCache`（15s TTL，只缓存昂贵的事件统计，最新快照永远实时点查 `limit=1` 计算 `online/delayed/offline` 三态与 `lag_seconds`）；单次查询复用波形采样与事件扫描，降采样算法 `downsample()` 强制保留首尾点、各字段极值（`min`/`max`）和故障/报警触发点，避免尖峰过压被均匀抽稀抹平！
- **前端防雪崩轮询与短/长窗双模式**：轮询在请求结算后才开启下一轮计时（慢响应不再被定时器自杀），页面切后台（`usePageVisible`）或连续 3 次失败自动暂停；短窗（15m/1h）渲染 3 层同步联图（运行状态色带 + 双联高清波形 + 故障/报警 `markLine/markArea`，间隔 >3s 断线留白）；长窗（6h/24h/7d）消费单次扫表的 `/health` 均值 + 峰谷包络带 + 事件频次柱图，点击任意事件柱一键下钻高清波形，或一键携带精准设备与时间窗跳转 `/workspace` 发起 AI 诊断！

---

## 4. 面试高频追问 Q&A

### Q1：为什么不用浏览器自带的 `Web Speech API`，或者纯云端方案，而要折腾 WebSocket KWS + 本地 SenseVoice？
**回答模板**：有三方面原因。第一，浏览器 `Web Speech API` 在国内网络基本不可用（Chrome 强依赖 Google 服务）且没有可控的离线唤醒词；第二，我们实测过云端免费 ASR（SiliconFlow），延迟在 2.3~12.9 秒间剧烈抖动，且非流式降级待命必须等 1.1 秒静音才上传，用户连着说“你好小图，查电压”时后半句直接被吞；第三，工业现场很多内网环境不能把音频全天上传云端。引入 3.3M `sherpa-onnx` 流式 KWS + 本地 `SenseVoice INT8` 后，待命态完全流式逐帧检测（150~300ms 命中），配合前端 `0.3s preroll` 缓冲保留连说开头，本地转写稳定在 90~211ms 且零云端费用，同时还保留了云端 OpenAI 兼容协议作为自动降级兜底。

### Q2：WebSocket 推送实时音频流，后端高并发时怎么防止阻塞 FastAPI 事件循环或者把 CPU 打满？
**回答模板**：做了三层防护：第一，WS 连接建连前用短效票据鉴权，单用户严格限制 1 条活跃连接（新连挤占旧连返回 `4409`），单帧限制 64 KiB，30 分钟空闲自动回收；第二，所有 `sherpa-onnx` 的 KWS 逐帧解码和 SenseVoice 转写都通过 `anyio.to_thread.run_sync` 放到工作线程，绝不阻塞主事件循环；第三，对于计算较重的 SenseVoice CPU 推理，额外用 `anyio.CapacityLimiter(1)` 限制并发推理数为 1，避免多个推理线程争抢 ONNX 内部线程池导致上下文切换雪崩和延迟劣化。

### Q3：流式对话里渲染大模型生成的 ECharts 图表，怎么处理“JSON 还没吐完”和“模型吐出恶意/非法配置”？
**回答模板**：两步解决。第一，在 Markdown AST 渲染层检测 ```` ```chart ```` 代码块围栏是否已闭合，流式输出未闭合时展示图表骨架屏，不尝试 `JSON.parse`，同时保持稳定组件 Key 避免后续正文流式追加时反复销毁重建已画好的图表；第二，围栏闭合后不直接把 JSON 丢给 ECharts，而是经过 `parseReportChart` 强校验白名单（限 128KB、只认 3 种图表声明结构、禁 `{}` 富文本注入、禁 HTML Tooltip、白名单色板、强制有限数值且空桶保持 `null`），校验不通过则安全降级展示原始声明，杜绝 XSS 和画布崩溃。

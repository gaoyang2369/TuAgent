# v5.2～5.2.1 实时唤醒 · 已验收，现场拾音待测

[实施计划](../plans/2026-12-08-003-streaming-voice.md) · [返回索引](README.md) · 起始提交 `0889af9`

[语音配置](../architecture/2026-12-08-003-web-voice-interaction-spec.md) · [WebSocket 契约](../architecture/2026-12-08-001-api-voice.md)

Chromium 使用合成音轨，已串联本地 KWS 和 SenseVoice。v5.2.1 提交后恢复待命，服务端 TTS 扩展默认关闭。桌面伴侣 V4 为可选方向。

## 待复验

- [ ] 在物理麦克风与车间噪声下测唤醒命中率、误唤醒、回声和说完到提交的延迟。将本地转写与云端延迟分开记录。

## 已完成

- [x] **V3.1** 验证短效票据、流式 KWS 与本地模型预热。[验收](../evidence/v5.2-streaming-voice/2026-12-08-009-voice-kws.md) `2515998`
- [x] **V3.2** 串联浏览器、唤醒与转写，验证断线降级和视觉反馈。[验收](../evidence/v5.2-streaming-voice/2026-12-08-010-voice-streaming.md) `f919b3e`
- [x] **v5.2.1** 合并待命入口，剥离唤醒词并恢复文字答复。[验收](../evidence/v5.2-streaming-voice/2026-12-08-011-voice-single-input.md) `7a88af2`

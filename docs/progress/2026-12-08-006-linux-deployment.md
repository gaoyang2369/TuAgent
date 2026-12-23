# Linux Docker 与内网 HTTPS · 服务已上线，端到端待验

[实施计划](../plans/2026-12-08-006-linux-deployment.md) · [返回索引](README.md) · 起始提交 `fbe69cd`

[部署指南](../architecture/2026-12-01-001-deployment.md) · [Windows 证书与麦克风](../architecture/2026-12-01-001-deployment.md#内网-https-与-windows-麦克风)

2026-12-09 已在内网 8443 启用 TLS。维持单实例、单 ASGI worker。建库任务和锁在进程内，异常中断后使用 rebuild 恢复。现场噪声采样见 [语音进度](2026-12-08-003-streaming-voice.md)。

## 待复验

- [ ] **D4** 在已信任根证书的 Windows 浏览器验证内网 HTTPS、麦克风授权与连说提交，记录浏览器和设备。
- [ ] **D5** 登录后刷新 SPA 深链，验证代理 SSE 分片实时到达和中止，记录首包与停止结果。
- [ ] **D6** 上传测试 PDF，核对授权 Range 返回 206 和跨账号拒绝，验证卷写入及容器重启后原件与索引仍可读。
- [ ] **D7** 在独立环境演练应用库与文件卷备份恢复，记录多用户容量和长时间运行结果。

## 已完成

- [x] **D1** 解析 Compose 配置，说明业务库、手册卷和语音模型迁移。[验收](../evidence/deployment/2026-12-08-016-linux-compose.md) `9685828`
- [x] **D2** 解决 npm 下载超时并构建两个镜像。[验收](../evidence/deployment/2026-12-09-001-docker-build.md) `34d3f3b`
- [x] **D3** 核验 HTTPS、健康检查、WebSocket 握手与静音推理。[验收](../evidence/deployment/2026-12-09-002-https-voice.md) `1053ef0`

# Web 语音 · Stage V1 · 2026-12-08

[v5.1 语音与录音修复 · 任务进度](../../progress/2026-12-08-002-web-voice-interaction.md) · `ba879b3`

基线为 v5.0 P3 提交 `a1559da`。在 backend 虚拟环境执行 `pytest -v`，148 项通过。运行 `ruff check .` 通过。7 项新增用例覆盖短码与设备纠偏、图表和长报告净化、游客鉴权、分用户窗口、音频大小与 MIME、密钥脱敏和浏览器播报回退。使用 httpx 模拟上游，验证 OpenAI SDK 实际生成的转写/合成请求及 MP3 响应。业务库为临时 SQLite，Alembic 仍提示重建 users 时舍弃旧匿名 CHECK。

代理关闭请求体缓冲。ASR 在鉴权后按累计字节限制 multipart 读取，并将内存暂存阈值设到整个请求上限。语音接口只做转写和合成。Docker 配置采用仓库现有根目录模板。真实云服务延迟、识别率与音色待联调。

# 解析 Compose 配置，说明业务库、手册卷和语音模型迁移

[Linux Docker 与内网 HTTPS · 任务进度](../../progress/2026-12-08-006-linux-deployment.md) · `fbe69cd`、`d093e4b`、`9685828`

根据原提交的交接记录整理。以下为当时结果，本次未重新部署。

- **2026-12-08 · Linux Docker 部署**。后端镜像支持可选的 CPU 本地语音依赖，Compose 支持唤醒与转写配置。默认和本地语音两组配置均通过 Compose 解析，后端 179 项测试通过。Linux 容器运行态待服务器验证。[部署手册](../../architecture/2026-12-01-001-deployment.md)

- **2026-12-08 · Linux Docker 部署与迁移指南精简重写**。重构 [部署与迁移指南](../../architecture/2026-12-01-001-deployment.md)，合并重复章节，以“同机已有业务 MySQL 迁移”为主线梳理源码传输、`.env.docker` 最小配置、数据卷一键导入、常见排障（宿主机 MySQL 连接/防火墙、浏览器 HTTPS 麦克风）与全新服务器差异步骤。

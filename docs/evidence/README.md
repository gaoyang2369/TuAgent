# 验证证据目录说明（Evidence）

本目录用于归档每个阶段的可复现验证证据，确保“已完成”有据可查、便于回溯与面试展示。

## 建议存放内容
- 各 Phase 验收清单与测试命令原始摘要（如 `phase-0-verification.md`、`phase-1-verification.md` 等）
- 关键安全验证记录（JWT 过期/吊销、跨用户 IDOR 越权拦截测试结果）
- SSE 流式与中止实测记录（curl/httpx 抓包片段、Nginx 代理无缓冲实测）
- PDF 异步建库耗时与遥测波形接口响应性能记录

## 命名规范
- `phase-<N>-verification.md`：对应 Phase N 的阶段验收证据
- `bench-<topic>-YYYYMMDD.md`：专项性能或压测证据

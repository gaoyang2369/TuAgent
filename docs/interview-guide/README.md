# 面试指南

先选简历亮点，再按主题查看实现、设计取舍与面试追问。

| 序号 | 文档 | 核心覆盖内容 | 面试重要度 |
|---|---|---|---|
| 总览 | **[简历与面试总览](2026-12-08-006-resume-and-interview.md)** | 亮点分级矩阵、3 套简历写法模板、诚实边界清单、2 分钟项目口述脚本、总览型面试题 | ⭐⭐⭐⭐⭐ |
| 01 | **[Agent 运行时与证据核验](2026-12-08-001-agent-runtime-and-anti-hallucination.md)** | 自研零重依赖 Agent 运行时、`_RunLoop` 异步状态机、并发工具调度与中断结算、渐进式 Skills、**反幻觉诊断硬核验**、只读遥测引擎 | ⭐⭐⭐⭐⭐ |
| 02 | **[混合检索与引用](2026-12-08-002-hybrid-retrieval-and-citation.md)** | 工业手册结构化解析、SQLite 关系型概念倒排索引、本地向量检索与熔断降级、**RRF 融合 + 条款级证据门控**、盲测数据权衡、三级引用在线溯源 | ⭐⭐⭐⭐⭐ |
| 03 | **[Harness 工程](2026-12-08-003-harness-engineering.md)** | **Agent Harness 工程体系**：20 题冻结评测基准与 A/B 门禁、Turn 级增量检查点与幂等重放、自校准 Token 预算压缩、弹性退避与配额限流、Flight Recorder 与可观测 | ⭐⭐⭐⭐⭐ |
| 04 | **[角色权限与安全](2026-12-08-004-rbac-and-agent-security.md)** | **AI Agent 纵深权限治理**：三角色模型与设备级隔离、防 Prompt 注入运行时硬拦截（`tool_guard`）、权限撤销即时失效、防 IDOR 与 JWT 并发防重放 | ⭐⭐⭐⭐ |
| 05 | **[实时语音与工作台](2026-12-08-005-realtime-voice-and-workbench-ux.md)** | **实时语音演进实战**（v5.1 云端瓶颈 → v5.2/v5.2.1 WebSocket 流式 KWS + 本地 SenseVoice INT8 + 0.3s 防吞字缓冲）、工作台思考/回答分流、受控 ECharts 解析器、实时监控面板 | ⭐⭐⭐⭐ |

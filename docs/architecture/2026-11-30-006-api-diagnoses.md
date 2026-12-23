# 6. 诊断报告归档接口（Diagnoses）

[API 通用约定与接口目录](2026-11-30-009-api-contract.md) · 路径前缀 `/api/v1`

| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/api/v1/diagnoses` | 分页检索当前用户的诊断归档（支持 `?table_name=&primary_code=&subject_type=&q=`） |
| `GET` | `/api/v1/diagnoses/{record_id}` | 获取单份完整 `DiagnosisRecord` 与 `markdown_report` |
| `GET` | `/api/v1/diagnoses/{record_id}/export` | 导出诊断报告（`?format=markdown`，响应 `Content-Disposition: attachment`） |
| `DELETE` | `/api/v1/diagnoses/{record_id}` | 删除当前用户的某条诊断归档 |

诊断列表的 `q` 匹配标题和摘要，列表返回摘要字段，详情返回 `record_json` 和 `markdown_report`。Markdown 导出文件名为 `{record_id}.md`。Trace 列表支持可选 `session_id`（非空，最长 36 字符），在 Service 层的 `user_scoped_query` 上叠加 SQL 过滤；分页 `total` 与 `usage` 的 `input_tokens`、`output_tokens`、`total_tokens` 均按相同条件汇总，且汇总不受分页大小影响。不传时保持当前用户全部运行统计；不存在或属于他人的会话返回空列表、零计数与零用量，管理员也不能跨用户读取私有 Trace。单次详情中的 `spans_json` 保留各轮及工具的单调时钟起止时间（秒）与 `duration_ms`，可相对本次运行的 `start` 绘图。

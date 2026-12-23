# ADR-005：PDF 手册多用户隔离与异步建库方案
- **决策**：
  - **存储隔离**：管理员上传的全局手册存放于 `storage/manuals/global/`；用户上传的私有手册存放于 `storage/manuals/users/{user_id}/`。
  - **索引策略**：按范围维护独立的 `manuals.sqlite3` 索引目录（全局目录 + 各用户私有目录），并在 `manual_jobs` 表追踪异步导入（`import_manual`）与向量化（`build_vectors`）全流程状态。
  - **接口安全**：PDF 原文下载/预览接口必须校验 `scope == 'global' OR owner_id == current_user.id`，禁止直接暴露静态文件目录。
- **说明**：当前核心解析器（`tuagent.manual.importer`）面向 SINAMICS 列表手册（4.2 节故障/报警格式，支持手动指定页码区间 `page_start:page_end`）。网页上传表单需收集对应的 `ManualEdition` 元数据（文档号、版次、设备系列、控制单元、固件版本等），并在解析失败时将 `ManualImportError` 清晰反馈给用户。

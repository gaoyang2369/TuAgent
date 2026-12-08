# TuAgent v5.4 手册溯源预览、悬停提示美化与实验室品牌定制实施计划

> **关联技术规范**：[v5.4 技术规范](../architecture/ux-citation-branding-spec.md)
>
> **关联决策记录**：[ADR-016](../product/product-decisions.md#adr-016v54-诊断引用在线溯源闭环自研冷白悬停提示与-sztumspic-实验室品牌定制)
>
> **前置基线**：v5.3 配额与用量管理已验收（commit `56bd619`）。零数据库迁移、零 `src/tuagent/` 核心 SDK 改动、零只读 `dcma` 写操作、零新增依赖。

---

## 阶段总览

| 阶段 | 目标 | 核心改动范围 | 状态 |
|---|---|---|---|
| **Stage U1** | 后端三级引用解析（`/manuals/resolve`）、内置基线 PDF 受控 Range 流式下载（`/manuals/baseline/{sha256}/file`）与上传前元数据自动探测（`/manuals/inspect`） | `backend/app/core/config.py`、`services/manual_baseline.py`、`services/manual_service.py`、`schemas/manuals.py`、`api/v1/manuals.py`、`backend/.env.example`、`docker-compose.yml`、`backend/tests/test_manuals.py` | ✅ 已验收 · [U1 后端验收](../evidence/v5.4-ux-citation-branding/ux-citation-branding-verification.md) |
| **Stage U2** | 前端接入权威溯源解析与上传自动预填、自研冷白精密 `<Tooltip>` 替换全站黑底原生 `title`、左上角/登录页/Favicon 替换 SZTU 校徽与新对话 MSPIC 实验室标识 + 全量回归与视觉验收 | `frontend/src/assets/sztu-logo.png`、`frontend/public/sztu-logo.png`、`index.html`、`api/types.ts`、`api/manuals.ts`、`components/primitives/Tooltip.tsx`、`PdfViewerPanel.tsx`、`CitationPreview.tsx`、`AppLayout.tsx`、`SessionRows.tsx`、`VoiceControl.tsx`、`VoiceOverlay.tsx`、`pages/LoginPage.tsx`、`ManualsPage.tsx`、`ReportsPage.tsx`、`WorkspacePage.tsx`、`styles.css`、单测、Playwright E2E 与验收文档 | ✅ 已验收 · [U2 验收与截图](../evidence/v5.4-ux-citation-branding/ux-citation-branding-verification.md#stage-u2-前端--2026-12-08) |

---

## Stage U1：后端溯源三级解析、基线原件 Range 服务与上传元数据探测

### U1.1 任务拆解
- [x] **可选配置与基线目录解析（`backend/app/core/config.py`、`.env.example`、`docker-compose.yml`）**：
  - `Settings` 新增可选字段 `default_manual_pdf_dir: Path | None = None`；未配置时默认取 `default_manual_index_dir.parent`。
  - `.env.example` 与 `docker-compose.yml` 补充可选注释项（保持向后兼容，无新增必填变量）。
- [x] **基线索引与原件安全映射模块（`backend/app/services/manual_baseline.py`）**：
  - 实现只读读取 `default_manual_index_dir / "manuals.sqlite3"` 的缓存函数（按 `mtime_ns` + `size` 缓存，校验 `PRAGMA user_version == 1`），返回全部基线条目（`document_number`、`edition`、`language`、`device_series`、`control_units`、`firmware_versions`、`sha256`）。
  - 实现受控基线 PDF 扫描函数：仅扫描基线 PDF 目录直接子级 `*.pdf`（不递归、校验 `resolved.is_relative_to(base_dir.resolve())` 防逃逸符号链接），按 `(path, mtime_ns, size)` 缓存 SHA-256，仅保留与基线索引 `sha256` 精确一致的条目映射。
  - 实现轻量 PDF 元数据探测函数 `inspect_pdf_metadata(pdf_path, sha256, settings)`：命中基线指纹时优先返回基线权威元数据并置 `matches_baseline=True`；未命中时使用 `pypdf.PdfReader` 解析文档 Info 与前 5 页文本，正则提取 `document_number`（如 `A5E...`）、`edition`（`MM/YYYY`）、`device_series`、`control_units`、`firmware_versions` 与 `language`，异常安全降级为空字段。
- [x] **三级引用解析、基线 Range 下载与上传探测接口（`backend/app/schemas/manuals.py`、`services/manual_service.py`、`api/v1/manuals.py`）**：
  - 在 `schemas/manuals.py` 新增 `ResolvedManualInfo`、`ResolvedManualList`、`DetectedManualMetadata`、`ManualInspectResponse`。
  - 抽取 `_serve_pdf_file(request, path, file_name)` 共享 `FileResponse` + HTTP `Range` / `If-Range` / `206` / `416` 处理，复用至 `GET /manuals/{manual_id}/file` 与 `GET /manuals/baseline/{sha256}/file`。
  - 在 `api/v1/manuals.py` 中，**确保注册于 `GET /{manual_id}` 之前**：
    1. `GET /api/v1/manuals/resolve?document_number=...&edition=...`（`CurrentUser`）：严格按 Level 1（`visible(user)` 精确元数据，大小写不敏感，`ready` 优先）→ Level 2（基线索引 `sha256` 桥接 `visible(user)` 手册）→ Level 3（基线索引匹配且本地存在同指纹 PDF）顺序返回解析结果。
    2. `GET /api/v1/manuals/baseline/{sha256}/file`（`CurrentUser`）：校验 64 位小写 hex `sha256`、核验基线索引与本地同指纹文件存在后，内联返回 PDF 并支持 HTTP Range；未命中一律 `404 NOT_FOUND`。
    3. `POST /api/v1/manuals/inspect`（挂载在 `upload_router`，校验 `authorize_write("private", user)`）：复用 `.pdf` 与 `%PDF-` 校验并写入临时文件计算 `sha256`（`finally` 必删），返回 `detected`、`matches_baseline` 与基于 `visible(user)` 过滤的 `duplicate_scopes`。
- [x] **后端测试与校验（`backend/tests/test_manuals.py`）**：
  - 新增单测覆盖：
    - Level 1：精确文档号/版次大小写不敏感匹配与 `ready` 优先。
    - Level 2：用户上传与基线同 SHA-256 但手填不同 `document_number`（如 `g120`）时，用基线文档号（如 `A5E33839529`）可成功解析到本人私有 PDF（`matched_by="sha256"`）；同时验证**另一用户（含游客）绝不会越权解析到该私有 PDF**，而是正确落到 Level 3 或空列表。
    - Level 3：未上传任何手册时，登录用户（含 `guest`）解析基线文档号返回 `matched_by="baseline"`，且 `GET /manuals/baseline/{sha256}/file` 支持完整下载、`Range: bytes=0-15`（206）与越界 Range（416）；目录内未登记于索引的“野 PDF”或非法 `sha256` 一律返回 `404`。
    - `POST /manuals/inspect`：工程师上传基线同源 PDF 准确返回权威元数据与 `matches_baseline=True`；上传自定义 PDF 正确提取封面/页内文档号与版次；`guest` 调用返回 `403 FORBIDDEN`；临时文件无残留。

### U1.2 验收标准
```powershell
python -m unittest discover -s tests -v
ruff check .
cd backend; .venv\Scripts\pytest -v; .venv\Scripts\ruff check .
```
- 无修改 `src/tuagent/`、`frontend/` 与数据库迁移文件；全部测试与 Ruff 通过后做 Stage U1 本地原子提交。

---

## Stage U2：前端溯源联动、冷白 `<Tooltip>` 原语与 SZTU/MSPIC 品牌定制

### U2.1 任务拆解
- [x] **校徽静态资产与页面图标（`frontend/src/assets/sztu-logo.png`、`frontend/public/sztu-logo.png`、`frontend/index.html`）**：
  - 从 `docs/assets/sztu-logo.png` 复制至 `frontend/src/assets/sztu-logo.png` 与 `frontend/public/sztu-logo.png`。
  - 在 `frontend/index.html` 添加 `<link rel="icon" type="image/png" href="/sztu-logo.png" />` 并将 `<title>` 更新为 `TuAgent · MSPIC 工业诊断工作台`。
- [x] **前端溯源解析与上传自动探测联动（`frontend/src/api/types.ts`、`api/manuals.ts`、`components/PdfViewerPanel.tsx`、`CitationPreview.tsx`、`pages/ManualsPage.tsx`）**：
  - `types.ts` 新增 `ResolvedManual`、`ManualInspectResult`；`manuals.ts` 新增 `manualsApi.resolve`、`manualsApi.inspect`，并将 `resolveManuals()` 升级为调用 `manualsApi.resolve`。
  - `PdfViewerPanel.tsx` 支持可选 `filePath?: string`（默认 `/manuals/${manualId}/file`），兼容基线 `/manuals/baseline/{sha256}/file`。
  - `CitationPreview.tsx` 消费 `ResolvedManual`：传入 `filePath={selected.file_path}`，无版次引用时自动回填 `canonical_edition || edition`，对 `baseline` / `sha256` 展示克制来源徽标与同源说明。
  - `ManualsPage.tsx` 的 `UploadModal` 改为受控表单，选文件/拖放后自动调用 `manualsApi.inspect(file)`（防竞态），自动预填文档编号、版次、语言、设备系列、控制单元与固件版本，并在命中基线时提示同源信息；失败静默降级不阻断手填。
- [x] **自研冷白精密 `<Tooltip>` 原语与全站替换（`frontend/src/components/primitives/Tooltip.tsx`、`primitives/index.ts`、`styles.css`、`AppLayout.tsx`、`ManualsPage.tsx`、`ReportsPage.tsx`、`SessionRows.tsx`、`WorkspacePage.tsx`、`VoiceControl.tsx`、`VoiceOverlay.tsx`）**：
  - 实现 `Tooltip.tsx`：Portal 挂载（`closest("dialog") ?? document.body`）、视口防溢出翻转、冷白微蓝配色与发丝描边、可选等宽快捷键微胶囊（`shortcut`）、6px 匹配箭头、`140ms` 延迟与 `prefers-reduced-motion` 适配、`role="tooltip"` + `aria-describedby`、点击/Escape 立即关闭、触控不粘连。
  - 在 `AppLayout.tsx` 左侧导航轨（Logo、导航项、快捷命令、头像、退出）及 `ManualsPage` / `ReportsPage` / `SessionRows` / `WorkspacePage` / `VoiceControl` / `VoiceOverlay` 接入 `<Tooltip>`，并彻底移除对应元素上的原生 `title` 属性（严禁残留双提示框）。
- [x] **左上角/登录页 SZTU 校徽与新对话 MSPIC 标识（`AppLayout.tsx`、`LoginPage.tsx`、`WorkspacePage.tsx`、`styles.css`）**：
  - `AppLayout.tsx` 左上角 `.brand` 替换 `<Cpu />` 为冷白圆角校徽卡（完整呈现 `sztu-logo.png`，不叠蓝底糊边），保留 `aria-label="TuAgent"` 与冷白 Tooltip `TuAgent · MSPIC 实验室`。
  - `LoginPage.tsx` `.login-brand` 替换 `<Cpu />` 为清晰 SZTU 校徽并展示 `SZTU · MSPIC LAB` 与工作台副标题。
  - `WorkspacePage.tsx`：新对话顶栏在 `<h2>新对话</h2>` 旁展示克制胶囊 `MSPIC`；空态区 `.chat-empty` 将 `<Sparkles />` 替换为 SZTU 校徽底座 + `SZTU · MSPIC LAB` 胶囊，工程师默认副标题融入 `MSPIC 实验室工业设备智能诊断平台`，保持原有角色主标题文本不变以兼容既有测试。
- [x] **测试、Playwright E2E、视觉检查与文档留档**：
  - 更新 `frontend/src/api/__tests__/lookup.test.ts` 与 `stage-g-context.test.tsx`，新增 `Tooltip` 原语、`UploadModal` 自动探测、校徽与 MSPIC 品牌展示单测。
  - 新增 Playwright Chromium E2E（模拟 API）并在 `1280px` 与 `390px` 视口验证：
    1. 左上角校徽清晰渲染（`naturalWidth > 0`）且悬停左轨弹出冷白自定义 Tooltip、DOM 无原生 `title`。
    2. 新对话顶栏与空态清晰展示 `MSPIC` / `SZTU · MSPIC LAB` 标识。
    3. 点击 `[A5E33839529 · P905]` 触发 `/manuals/resolve` 并正常打开 PDF 溯源弹窗（不出现「该引用尚无可预览的在线原件」）。
    4. 零横向溢出，保存验收截图至 `docs/evidence/v5.4-ux-citation-branding/`。
  - 写入验收报告 `docs/evidence/v5.4-ux-citation-branding/ux-citation-branding-verification.md`，更新本计划勾选状态与 `docs/progress/current-status.md`。

### U2.2 验收标准
```powershell
python -m unittest discover -s tests -v
ruff check .
cd backend; .venv\Scripts\pytest -v; .venv\Scripts\ruff check .
cd ..\frontend; npm run typecheck; npm run lint; npm test; npm run build; npm run test:e2e
```
- 全部测试、类型检查、Lint、E2E 与生产构建通过；不修改 `src/tuagent/` 核心 SDK 与只读 `dcma`；完成 Stage U2 本地原子提交。

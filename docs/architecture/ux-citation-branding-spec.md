# TuAgent v5.4 手册溯源在线预览、悬停提示美化与实验室品牌定制技术规范

> **对应决策记录**：[ADR-016](../product/product-decisions.md#adr-016v54-诊断引用在线溯源闭环自研冷白悬停提示与-sztumspic-实验室品牌定制)
>
> **对应实施计划**：[ux-citation-branding-plan.md](../plans/ux-citation-branding-plan.md)
>
> **架构红线**：零数据库迁移、零 `src/tuagent/` 核心 SDK 修改、零只读 `dcma` 写入、零新增第三方依赖、严格保持多用户私有手册隔离（防 IDOR）。

---

## 1. 问题根因实证总结

针对 2026-12-08 实机诊断工作台复查发现的三项问题，已通过源码、本地磁盘与 SQLite 索引完成定位：

1. **诊断依据 `[A5E33839529 · P905]` 点击弹出「该引用尚无可预览的在线原件」**：
   - 本地内置基线 PDF（`.manual/g120-cu240be-2-0223-en.pdf`，5,138,772 字节）与用户上传至私有知识库的 PDF（`storage/manuals/users/<uid>/pdfs/<manual_id>.pdf`，5,138,772 字节）具有**完全相同的 SHA-256**：
     `d6a1e4b9728de4d577b00dd5a81af761c7f57809afbe2557791d3870054912af`。
   - `.manual/index/manuals.sqlite3` 中登记的官方元数据为 `document_number = "A5E33839529"`、`edition = "02/2023"`、`language = "en-US"`、`device_series = "G120"`；而用户通过 `ManualsPage.tsx` 上传表单手工录入时因无 PDF 元数据自动解析，填写成了 `document_number = "g120"`、`edition = "12/2026"`、`firmware_versions = ["V1"]`。
   - 对话运行时 `manual_runtime.index_dirs()` 同时检索内置基线与用户私有索引，Agent 输出引用 `[A5E33839529 · P905]`；前端 `CitationPreview.tsx` 调用 `resolveManuals("A5E33839529", "")` 仅查询 `GET /api/v1/manuals?q=A5E33839529` 并做 `item.document_number === "A5E33839529"` 严格字符串匹配，既查不到未入业务库的基线原件，也匹配不到同 SHA-256 但文档号为 `g120` 的用户私有手册，导致点击无法查看原文。
2. **鼠标悬停样式为黑底原生框**：
   - `AppLayout.tsx` 左侧 56px 导航轨图标、`ManualsPage.tsx` / `ReportsPage.tsx` / `SessionRows.tsx` 行内图标按钮及 `VoiceControl.tsx` 均直接使用了浏览器原生 HTML `title` 属性。在 Windows 深色主题/Chromium 下表现为黑底方框、延迟显现且位置不可控，与冷白精密 OKLCH 配色体系冲突。
3. **品牌 Logo 与新对话实验室归属展示不足**：
   - 左上角 `.brand-icon` 与 `LoginPage.tsx` 使用 Lucide `<Cpu />` 占位图标；`WorkspacePage.tsx` 新对话空态（`.chat-empty`）使用 `<Sparkles />`，未展示深圳技术大学（SZTU）校徽与 MSPIC 实验室标识。

---

## 2. 模块一：诊断引用在线溯源闭环与上传元数据自动探测（Backend + Frontend）

### 2.1 后端配置增量（向后兼容）

在 `backend/app/core/config.py` 的 `Settings` 中新增一项可选配置（零必填项）：

```python
default_manual_pdf_dir: Path | None = None
```

- **默认解析逻辑**：若 `default_manual_pdf_dir` 已配置则取该路径；否则默认取 `settings.default_manual_index_dir.parent`（本机默认即仓库 `.manual/`，Docker 默认即 `/app/storage/baseline/`）。
- 同步在 `backend/.env.example` 与 `docker-compose.yml` 补充注释说明（不要求现有环境修改 `.env`）。

### 2.2 基线索引与原件安全映射服务

在 `backend/app/services/` 新增独立只读模块 `manual_baseline.py`（或在 `manual_service.py` 拆出清晰函数），负责：

1. **读取基线索引元数据**：
   - 仅当 `settings.default_manual_index_dir / "manuals.sqlite3"` 存在时，以只读方式（`file:<path>?mode=ro` URI 或普通只读查询，校验 `PRAGMA user_version == 1`）查询 `SELECT manifest, sha256 FROM manuals`。
   - 解析 `manifest` JSON 获取 `document_number`、`edition`、`language`、`device_series`、`control_units`、`firmware_versions` 及 `sha256`。
   - 按 `(index_path, mtime_ns, size)` 轻量内存缓存解析结果，文件变更时自动失效。
2. **受控扫描基线 PDF 目录（严防目录遍历与未索引文件泄露）**：
   - 仅枚举基线 PDF 目录的**直接子文件**（`dir.iterdir()` 筛选 `*.pdf`，禁止递归子目录）。
   - 对候选文件做 `resolved = path.resolve()` 校验，必须满足 `resolved.is_file()` 且 `resolved.is_relative_to(base_dir.resolve())`（拦截逃逸符号链接）。
   - 按 `(resolved, stat.st_mtime_ns, stat.st_size)` 内存缓存 SHA-256（避免每次请求重算 5MB 文件哈希）。
   - 仅建立「`sha256 ∈ 基线索引 manuals.sha256`」的映射表 `sha256 -> (resolved_path, file_name, file_size_bytes)`；**任何未登记在基线索引中的本地 PDF 均不可见、不可下载**。

### 2.3 三级优先级引用解析接口：`GET /api/v1/manuals/resolve`

- **权限**：所有已登录用户（`CurrentUser`，含 `guest` / `engineer` / `admin`）。
- **路由顺序**：必须在 `backend/app/api/v1/manuals.py` 中注册于 `GET /{manual_id}` **之前**。
- **查询参数**：
  - `document_number: str`（必填，去首尾空白，`min_length=1, max_length=128`）
  - `edition: str = ""`（可选，去首尾空白，`max_length=64`）
- **三级解析顺序（严格多用户隔离）**：
  1. **Level 1 — 用户可见手册元数据匹配 (`matched_by = "metadata"`)**：
     - 查询 `Manual` 表满足 `visible(user)` 且 `func.lower(Manual.document_number) == doc.casefold()`；若传入 `edition` 则附加 `func.lower(Manual.edition) == ed.casefold()`。
     - 若存在 `status == "ready"` 记录则优先返回 `ready` 集合，否则返回全部匹配项（按 `created_at desc` 排序）。
  2. **Level 2 — 基线索引 SHA-256 桥接当前用户可见手册 (`matched_by = "sha256"`)**：
     - 仅当 Level 1 无结果时执行。
     - 在全局生效基线索引中查找 `document_number.casefold() == doc.casefold()`（若传入 `edition` 则亦匹配 `edition.casefold()`）对应的 `sha256` 集合及对应基线 `canonical_document_number` / `canonical_edition`。
     - 用该 `sha256` 集合在 `Manual` 表中查询满足 `visible(user)` 的记录（优先 `status == "ready"`）。
     - **隔离保证**：严格通过 `visible(user)` 过滤，确保用户 A 的私有上传绝不会通过 SHA-256 暴露给用户 B 或 `guest`。
  3. **Level 3 — 内置基线 PDF 受控直接预览 (`matched_by = "baseline"`)**：
     - 仅当 Level 1 与 Level 2 均无结果时执行（适用于 `guest` 游客、新注册工程师，或尚未手动上传 PDF 的场景）。
     - 在基线索引匹配的条目中，筛选能在基线 PDF 目录找到 SHA-256 一致物理 PDF 的条目，组装虚拟只读解析项返回。
- **响应格式（`200 OK`）**：

```json
{
  "items": [
    {
      "id": "98fd3c62-db7b-4938-834c-80591ad72112",
      "source": "manual",
      "matched_by": "sha256",
      "file_path": "/manuals/98fd3c62-db7b-4938-834c-80591ad72112/file",
      "document_number": "g120",
      "edition": "12/2026",
      "canonical_document_number": "A5E33839529",
      "canonical_edition": "02/2023",
      "language": "en",
      "file_name": "g120-cu240be-2-0223-en.pdf",
      "scope": "private",
      "status": "ready"
    }
  ]
}
```

当命中 Level 3 基线原件时：
- `id`: `"baseline:<sha256前16位>"`
- `source`: `"baseline"`
- `matched_by`: `"baseline"`
- `file_path`: `"/manuals/baseline/<64位sha256>/file"`
- `scope`: `"global"`，`status`: `"ready"`
- `document_number` / `canonical_document_number` 均为基线索引文档号，`edition` / `canonical_edition` 为基线索引版次。

> **说明**：`file_path` 统一使用相对 `/api/v1` 前缀的 API 路径（例如 `/manuals/{id}/file` 或 `/manuals/baseline/{sha256}/file`），方便前端 `PdfViewerPanel` 直接复用 `request(filePath)` 与 `${API_BASE}${filePath}`，无需硬编码域名。

### 2.4 受控基线原件流式接口：`GET /api/v1/manuals/baseline/{sha256}/file`

- **权限**：`CurrentUser`（所有已登录用户，含 `guest`；未登录返回 `401`）。
- **路由顺序**：必须注册在 `GET /{manual_id}` 之前。
- **安全校验**：
  - `sha256` 必须匹配正则 `^[0-9a-f]{64}$`（大小写归一化为小写后再校验），不合法直接 `404 NOT_FOUND`。
  - 通过基线扫描器核验该 `sha256` 既存在于基线 SQLite 索引、又对应基线目录内真实存在且 SHA-256 校验通过的 PDF 文件；否则返回 `404 NOT_FOUND`。
- **HTTP Range 复用**：
  - 将现有 `GET /api/v1/manuals/{manual_id}/file` 中的 `FileResponse` + `Range` / `If-Range` / `400` / `416` 处理逻辑抽为共享辅助函数 `_serve_pdf_file(request, path, file_name)`，两条文件路由完全一致地支持 PDF.js 分片加载（`bytes=0-0` 探测 + 64KB Range 请求），确保直达第 905 页秒开。

### 2.5 上传前 PDF 元数据自动探测接口：`POST /api/v1/manuals/inspect`

- **权限**：与私有上传一致，校验 `authorize_write("private", user)`（`guest` 返回 `403 FORBIDDEN`），挂载在 `upload_router`（复用 `ManualUploadRoute` 上传大小限制）。
- **处理流程**：
  1. 校验 `.pdf` 扩展名与 `%PDF-` 魔数，并流式写入临时目录计算 `sha256`（`finally` 中无条件删除临时文件，绝不污染正式存储与数据库）。
  2. 首先检查 `sha256` 是否命中内置基线索引；若命中，直接填充基线 manifest 中的权威字段，并设 `matches_baseline = True`。
  3. 亦检查该 `sha256` 是否已在当前用户可见的 `Manual` 表中上传过（返回 `duplicate_scopes: list[Scope]`，仅基于 `visible(user)` 过滤，避免向他人泄露私有上传存在性）。
  4. 若未命中基线，使用已安装的 `pypdf.PdfReader` 轻量读取 PDF Info（`/Title`、`/Subject`）与前 5 页文本（在 `asyncio.to_thread` 中执行，解析异常安全降级为全空字段，不报 500）：
     - `document_number`：正则 `\bA5E[0-9A-Z]{6,}(?:-[0-9A-Z]+)?\b`（西门子标准文档号）
     - `edition`：正则 `\b(0[1-9]|1[0-2])/(19|20)\d{2}\b`（如 `02/2023`）
     - `device_series`：正则 `\bSINAMICS\s+[A-Z]\d{3}[A-Z0-9-]*\b`（匹配如 `SINAMICS G120`）
     - `control_units`：正则 `\bCU\d{3}[A-Z0-9_-]*\b` 去重保序（如 `CU240B-2`, `CU240E-2`, `CU240E-2_PN`）
     - `firmware_versions`：正则 `\b(?:V?\d+\.\d+(?:\s*SP\d+)?(?:\s*HF\d+)?)\b`（避开日期与章节号，如 `4.7 SP14` / `V4.7 SP10`）去重保序
     - `language`：基于内容/标题识别 `en-US` / `zh-CN` / `en`（默认 `"en"`）
- **响应格式（`200 OK`）**：

```json
{
  "sha256": "d6a1e4b9...",
  "page_count": 942,
  "matches_baseline": true,
  "duplicate_scopes": ["private"],
  "detected": {
    "document_number": "A5E33839529",
    "edition": "02/2023",
    "language": "en-US",
    "device_series": "SINAMICS G120",
    "control_units": ["CU240B-2", "CU240E-2"],
    "firmware_versions": ["4.7 SP14"]
  }
}
```

### 2.6 前端溯源与上传预填交互

1. **`frontend/src/api/manuals.ts` & `types.ts`**：
   - 新增 `ResolvedManual` 与 `ManualInspectResult` 类型。
   - `manualsApi` 新增 `resolve(document_number, edition)`（`GET /manuals/resolve`）与 `inspect(file)`（`POST /manuals/inspect`）。
   - `resolveManuals(document_number, edition)` 改为调用 `manualsApi.resolve(document_number, edition)` 并返回 `items`（保留 `ready` 优先逻辑，供 `CitationPreview` 与单测统一使用）。
2. **`frontend/src/components/PdfViewerPanel.tsx`**：
   - 新增可选属性 `filePath?: string`，默认回落至 `/manuals/${manualId}/file`，对 `probe` 与 `getDocument.url` 均使用 `${API_BASE}${path}`，确保既有调用零破坏，同时支持 `/manuals/baseline/{sha256}/file`。
3. **`frontend/src/components/CitationPreview.tsx`**：
   - 当 `target.manual_id` 存在时沿用 `manualsApi.get(target.manual_id)` 并包装为 `ResolvedManual`；否则调用 `resolveManuals(target.document_number, target.edition)`。
   - 版次展示优先取 `target.edition || selected?.canonical_edition || selected?.edition || "待核验"`，消除点击 `[A5E33839529 · P905]` 时空白版次造成的“待核验”困扰。
   - 根据 `selected.matched_by` 显示克制的来源徽标：
     - `baseline`：`<Badge>内置基线原件</Badge>`
     - `sha256`：`<Badge>文件指纹匹配</Badge>`，并在标题下以小字说明 `对应知识库原件：{selected.file_name}（登记编号 {selected.document_number} · {selected.edition}）`
   - 渲染 `<PdfViewerPanel key={`${selected.id}:${target.pdf_page}`} manualId={selected.id} filePath={selected.file_path} initialPage={target.pdf_page} />`。
4. **`frontend/src/pages/ManualsPage.tsx`（`UploadModal`）**：
   - 将文档编号、版次、语言、设备系列、控制单元、固件版本表单项改为受控输入（默认值保持一致），并在用户选择或拖放 `.pdf` 文件后自动触发 `manualsApi.inspect(file)`（带请求序列号防竞态覆盖）。
   - 识别期间在表单顶部展示轻量行内提示「正在识别 PDF 手册元数据…」，完成后自动填充识别到的非空字段并提示「已自动识别手册信息，提交前可按需微调」；若 `matches_baseline === true`，额外给出柔和提示「该 PDF 与系统内置 G120 基线手册同源，系统已默认支持在线原文溯源；如需独立归档仍可继续上传」。
   - 探测失败时静默降级，不阻断用户手动填写与提交。

---

## 3. 模块二：自研冷白精密 `<Tooltip>` 原语（消除全站黑底原生提示）

### 3.1 设计规范（严守 ADR-007 OKLCH 冷白精密风格）

| 视觉维度 | 规范值 | 说明 |
|---|---|---|
| 浮层背景 | `color-mix(in oklch, var(--bg-surface) 95%, var(--accent-soft))`（近似 `#FBFCFF`） | 极微冷蓝白，在纯白与冷灰背景上均有精致层次 |
| 边框 | `1px solid color-mix(in oklch, var(--accent) 18%, var(--border-strong))` | 1px 发丝冷蓝灰描边，呼应主强调色 |
| 阴影 | `0 8px 22px -6px oklch(0.22 0.04 260 / 0.14), 0 2px 6px -2px oklch(0.22 0.03 260 / 0.06)` | 轻盈精密浮层阴影，绝不使用厚重黑影 |
| 圆角与内边距 | `border-radius: var(--radius-sm)`（`7px`），`padding: 6px 10px` | 锐利克制，支持多行最大宽度 `260px` |
| 主文案排版 | `color: var(--text-primary)`（`#182234`），`font-size: 12px`，`font-weight: 500`，`line-height: 1.4` | 高对比度清晰可读 |
| 快捷键徽标 | `font-family: var(--font-mono)`，`font-size: 11px`，`color: var(--accent)`，`background: var(--accent-soft)`，`padding: 1px 5px`，`border-radius: 4px` | 用于 `Ctrl+K`、`Alt+V` 等快捷提示 |
| 指示箭头 | `7px × 7px` 旋转 45° 同底色同描边菱形指针，随 `side` 自动定位 | 明确视觉指向触发图标 |
| 交互动效 | `140ms` 延迟显现，`120ms cubic-bezier(0.16, 1, 0.3, 1)` 淡入 + `3px` 轻位移；`@media (prefers-reduced-motion: reduce)` 关闭位移 | 划过不闪烁，停顿即优雅显现 |

### 3.2 原语实现：`frontend/src/components/primitives/Tooltip.tsx`

- **API 设计**：

```tsx
export interface TooltipProps {
  content: ReactNode;
  shortcut?: string;
  side?: "right" | "top" | "bottom" | "left";
  delayMs?: number;
  disabled?: boolean;
  children: ReactElement<Record<string, unknown>>;
}
```

- **核心工程要点**：
  1. **Portal + 视口防溢出**：复用 `Popover.tsx` 成熟方案，使用 `createPortal` 挂载到 `anchor.closest("dialog") ?? document.body`（避免被固定侧栏、表格容器或 `<dialog>` 裁剪），在 `useLayoutEffect` 中结合 `getBoundingClientRect()` 与 `visualViewport` 计算坐标，超出视口时自动翻转方向（如桌面端左侧轨 `side="right"`，在 `<=700px` 移动端顶部导航栏自动翻转为 `bottom`）。
  2. **无障碍与零冲突**：
     - 给提示层设置 `role="tooltip"` 和唯一 `id`，在打开态通过 `aria-describedby` 关联触发元素；保留原有 `aria-label` 与 `.sr-only`，确保 `getByRole("link", { name: "诊断工作台" })` 等既有测试与读屏体验 100% 兼容。
     - **严禁在被包裹元素上保留原生 `title` 属性**，否则浏览器仍会在自定义提示之上叠出黑底原生框。
  3. **防遮挡与防触控粘连**：
     - 触发元素 `onPointerDown`（用户点击导航/按钮/Popover 触发器）或按下 `Escape` 时立即关闭 Tooltip，不与 `Popover` / `ActionMenu` / `Modal` 重叠。
     - 忽略 `pointerType === "touch"` 的鼠标模拟 hover，避免手机点击后提示气泡残留。
     - 响应 `onFocus`（键盘聚焦 `:focus-visible` 时可见）与 `onBlur`，保证键盘操作者也能看到图标说明。
  4. **统一导出**：在 `frontend/src/components/primitives/index.ts` 导出 `Tooltip` 与 `TooltipProps`。

### 3.3 全站替换清单

| 文件 | 替换元素 | 提示文案与方向 |
|---|---|---|
| `components/AppLayout.tsx` | 品牌 Logo、5 个导航链接、快捷命令、账户头像、退出登录 | 桌面 `side="right"`（`<=700px` 自动 `bottom`），快捷命令带 `shortcut="Ctrl+K"`；全部移除原生 `title` |
| `pages/ManualsPage.tsx` | 预览 PDF、任务历史、重建索引、删除手册、刷新手册 | `side="top"`，移除原生 `title` |
| `pages/ReportsPage.tsx` | 导出 Markdown、删除报告 | `side="top"`，移除原生 `title` |
| `components/SessionRows.tsx` | 保存会话标题、取消重命名 | `side="top"`，移除原生 `title` |
| `pages/WorkspacePage.tsx` | 展开/折叠分析规划按钮 | `side="bottom"`（无原生 `title`，补齐一致悬停提示） |
| `components/VoiceControl.tsx` & `VoiceOverlay.tsx` | 语音待命按钮（带 `shortcut="Alt+V"`）、停止/取消按钮 | `side="top"`，移除原生 `title` |

---

## 4. 模块三：深圳技术大学（SZTU）校徽与 MSPIC 实验室品牌定制

### 4.1 静态资产归位

- 校徽原图已归档于仓库 [docs/assets/sztu-logo.png](../assets/sztu-logo.png)（`908 × 1024` RGBA 透明底，深钴蓝盾形构图，与系统 `--accent` 精密钴蓝天然契合）。
- 前端实施时复制为两份：
  1. `frontend/src/assets/sztu-logo.png`：供 `AppLayout.tsx`、`LoginPage.tsx`、`WorkspacePage.tsx` 通过 Vite ES Module 静态导入（自动带内容哈希，不依赖根路径假设）。
  2. `frontend/public/sztu-logo.png`：供 `frontend/index.html` 作为浏览器标签页 Favicon：
     ```html
     <link rel="icon" type="image/png" href="/sztu-logo.png" />
     <title>TuAgent · MSPIC 工业诊断工作台</title>
     ```

### 4.2 左上角导航轨与登录页校徽规范

1. **左上角导航轨（`AppLayout.tsx` `.brand`）**：
   - 替换 `<span className="brand-icon"><Cpu /></span>` 为清晰展示的校徽容器：
     - **严禁继续使用蓝色实心底块**（深蓝校徽叠蓝底会完全糊边）；改为洁净冷白圆角徽标卡：`width: 38px; height: 38px`（移动端 `<=700px` 为 `34px × 34px`），`background: var(--bg-surface)`，`border: 1px solid var(--border-subtle)`，`border-radius: var(--radius-md)`，`padding: 3px`，`box-shadow: var(--shadow-xs)`，悬停时边框淡转为 `color-mix(in oklch, var(--accent) 35%, var(--border-strong))`。
     - 内部 `<img src={sztuLogo} alt="深圳技术大学" className="brand-logo-img" />` 使用 `width: 100%; height: 100%; object-fit: contain; display: block`。
   - 保持 `<NavLink to="/workspace" className="brand" aria-label="TuAgent">` 与冷白 `<Tooltip content="TuAgent · MSPIC 实验室" side="right">`，兼顾既有测试与清晰品牌提示。
2. **登录页（`LoginPage.tsx` `.login-brand`）**：
   - 将 `<span className="brand-icon"><Cpu /></span>` 替换为清晰醒目的校徽容器（`.login-logo-frame`，约 `54px × 60px`，无遮挡完整呈现深圳技术大学盾徽），其下展示：
     - `<h1>TuAgent</h1>`
     - `<span className="lab-pill">SZTU · MSPIC LAB</span>`
     - `<p>SINAMICS G120 智能诊断工作台</p>`

### 4.3 工作台「新对话」与空态区实验室标识（MSPIC）

1. **新对话顶栏（`WorkspacePage.tsx`）**：
   - 当 `!session.id`（草稿/新对话状态）时，顶栏保持 `<h2>新对话</h2>` 语义不变，并在标题右侧紧邻一枚克制的冷蓝等宽实验室微标签：
     ```tsx
     <div className="draft-title">
       <h2>新对话</h2>
       <span className="lab-tag">MSPIC</span>
     </div>
     ```
   - 样式：`font-family: var(--font-mono)`、`font-size: 11px`、`font-weight: 600`、`letter-spacing: 0.08em`、`color: var(--accent)`、`background: var(--accent-soft)`、`border: 1px solid color-mix(in oklch, var(--accent) 18%, transparent)`、`border-radius: var(--radius-pill)`、`padding: 2px 8px`。
2. **新对话空态欢迎区（`WorkspacePage.tsx` `.chat-empty`，对应用户圈选批注区域）**：
   - 将原有通用 `<Sparkles />` 替换为**深圳技术大学校徽 + MSPIC 实验室身份徽章组合**：
     ```tsx
     <div className="empty-brand">
       <span className="empty-brand-emblem">
         <img src={sztuLogo} alt="深圳技术大学" />
       </span>
       <span className="lab-pill">SZTU · MSPIC LAB</span>
     </div>
     ```
   - 徽标底座 `.empty-brand-emblem`：`width: 56px; height: 56px; padding: 6px; border-radius: var(--radius-lg); background: var(--bg-surface); border: 1px solid var(--border-subtle); box-shadow: var(--shadow-sm)`，呈现精密学术实验室仪器铭牌质感。
   - 角色权限主标题保持既有精确文本，确保所有 RBAC 单测零回归：
     - 工程师（已分配设备）：`从设备现象开始诊断`
     - 游客：`查询设备数据与故障码`
     - 未分配设备：`暂未分配负责设备`
   - 工程师默认副标题自然融入实验室身份：`MSPIC 实验室工业设备智能诊断平台 · 描述故障、指定时间窗，或从以下问题开始。`（游客与未分配设备保留原有权限引导语）。

---

## 5. 回归边界与验收标准

- **不修改项**：`src/tuagent/` 核心 SDK、数据库表结构与 Alembic 迁移脚本、只读 `dcma` 数据源、根 `pyproject.toml` 与 `backend/pyproject.toml` / `frontend/package.json` 依赖。
- **测试覆盖**：
  - 后端：引用三级解析（精确匹配 / SHA-256 跨元数据桥接 / 基线 PDF 兜底）、私有手册 SHA-256 跨用户防越权、基线 PDF 路径防逃逸与 Range 206/416、未索引 PDF 拒绝 404、`guest` 调用 `/manuals/inspect` 返回 403、`inspect` 命中基线与通用 PDF 提取。
  - 前端：更新 `lookup.test.ts` 与 `stage-g-context.test.tsx` 适配 `/manuals/resolve` 并补测 `baseline` / `sha256` 展示；新增 `Tooltip` 原语单测（悬停显现、快捷键显示、Escape/点击关闭、键盘聚焦、无原生 `title`）；新增 `UploadModal` 自动探测预填单测；新增 SZTU 校徽与 MSPIC 标识单测；Playwright Chromium 1280px & 390px 全链路视觉与交互 E2E + 验收截图留档。

# ADR-016：v5.4 诊断引用在线溯源闭环、自研冷白悬停提示与 SZTU/MSPIC 实验室品牌定制
- **背景**：截至 v5.3 收官，实机使用集中暴露出三项体验与品牌呈现缺口：
  1. **诊断引用 `[A5E33839529 · P905]` 点击无法预览原件**：经核对本地磁盘与索引数据库，内置基线索引（`.manual/index/manuals.sqlite3`）中的 `A5E33839529 (02/2023)` 与用户私有上传的 `g120-cu240be-2-0223-en.pdf` 为比特级同一文件（相同 `sha256`：`d6a1e4b9...`），但前端上传弹窗缺少 PDF 元数据自动解析导致手填为 `g120 · 12/2026`；同时后端既未通过 `sha256` 将基线引用桥接到用户可见手册，也未对 `.manual/` 同级基线 PDF 提供受控 Range 预览接口，致使前端仅凭 `document_number` 精确过滤时恒返回空列表。
  2. **原生 `title` 悬停提示样式割裂**：左侧 56px 图标轨与行内纯图标操作按钮全部依赖浏览器原生 `title` 属性，在 Windows 深色/Chromium 环境下弹出黑底方框且延迟约 1 秒，与全站 OKLCH 冷白精密工业风严重违和。
  3. **品牌与实验室归属辨识度不足**：左上角及登录页仍使用通用 `<Cpu />` 芯片占位图标，工作台新对话空态使用通用 `<Sparkles />`，未体现深圳技术大学（SZTU）校徽及 MSPIC 实验室身份。
- **决策**：
  1. **三级优先级在线引用解析 + 上传自动探测（零迁移、严守隔离）**：
     - 后端新增 `GET /api/v1/manuals/resolve`，按「用户可见手册精确元数据 → 基线索引 `sha256` 桥接当前用户可见手册 → 内置基线目录受控原件」三级顺序解析引用，既立即修复既有历史会话中 `[A5E33839529 · P905]` 的原文直达预览，又严格保障私有手册隔离（仅查 `visible(user)`，严禁跨用户借用他人私有 PDF）。
     - 后端新增受 JWT 鉴权保护的 `GET /api/v1/manuals/baseline/{sha256}/file`（仅允许访问 `sha256` 精确存在于基线索引且位于限定基线目录直接子级的 `.pdf`，支持 HTTP Range 206/416 分片加载）。
     - 后端新增 `POST /api/v1/manuals/inspect`（限 `manual:manage_private`），在用户选中 PDF 后读取文件头元数据、前 5 页文本及基线指纹，自动预填文档编号、版次、设备系列、控制单元与固件版本，从源头消除人工误填导致的引用脱节。
  2. **零依赖自研冷白精密 `<Tooltip>` 原语**：
     - 在 `frontend/src/components/primitives/Tooltip.tsx` 打造统一悬停/焦点提示原语，基于 Portal 与视口防溢出翻转定位，采用冷白微蓝表面、发丝边框、`--shadow-popover`、等宽快捷键微胶囊与 140ms 轻过渡；全面替换左侧导航轨及高频纯图标按钮上的原生 `title` 属性（保留 `aria-label` 与键盘无障碍）。
  3. **深圳技术大学（SZTU）校徽与 MSPIC 实验室品牌整合**：
     - 归档校徽原图至 `docs/assets/sztu-logo.png`，由前端引入至 `frontend/src/assets/sztu-logo.png` 与 `frontend/public/sztu-logo.png`（含浏览器 Favicon），替换左上角导航轨与登录页 `<Cpu />` 占位图标（使用冷白微底/透明容器保持深蓝盾形校徽清晰不糊边）。
     - 在工作台「新对话」顶栏与空态 Hero 区自然融入 `SZTU · MSPIC LAB` / `MSPIC` 实验室标识，兼顾学术工业质感与既有角色权限空态文案。
- **架构红线复核**：零数据库迁移、零 `src/tuagent/` 核心 SDK 修改、零只读 `dcma` 写入、零新增前后端第三方依赖。
- **详细规范与实施计划**：见 [技术规范](../architecture/2026-12-08-005-ux-citation-branding-spec.md) 与 [实施计划](../plans/2026-12-08-005-ux-citation-branding.md)。

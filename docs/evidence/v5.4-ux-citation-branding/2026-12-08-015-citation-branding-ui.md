# 手册溯源与品牌 · Stage U2 前端 · 2026-12-08

[v5.4 引用预览与品牌 · 任务进度](../../progress/2026-12-08-005-ux-citation-branding.md) · `6814494`

实施基线为 Stage U1 提交 `c70b550`。引用预览消费服务端返回的原件路径和权威版次，保留已有手册 ID 的入口。知识库弹窗支持选择或拖入 PDF，探测期间可继续编辑。换文件时撤销前一次探测并清除旧建议，手填值优先。

| 浏览器画面 | 1280 × 900 | 390 × 844 |
| --- | --- | --- |
| 新对话顶栏、SZTU 校徽与 MSPIC 欢迎区 | [桌面工作台](workspace-1280.png) | [移动工作台](workspace-390.png) |
| 导航校徽悬停提示 | [桌面右侧提示](tooltip-1280.png) | [移动底部提示](tooltip-390.png) |
| 基线手册第 905 页、来源与权威版次 | [桌面预览](citation-1280.png) | [移动预览](citation-390.png) |

两种视口均验证校徽原图宽度为 908px、导航图标没有原生 `title`、提示框底色接近冷白，且三个截图状态的页面横向溢出均为 0px。原语单测覆盖弹窗内 Portal、140ms 延时、快捷键、键盘聚焦、Escape、点击和触控。

浏览器使用模拟业务 API 与可重复生成的 942 页测试 PDF。点击 `[A5E33839529 · P905]` 后，浏览器携带鉴权头访问解析及基线文件接口，首个 Range 为 `bytes=0-0`。PDF.js 绘出第 905 页文字，版次显示为 `02/2023`，随后可翻至第 906 页。真实厂家原件的核验结果见上方 U1 记录。

| 工作目录 | 命令 | 结果 |
| --- | --- | --- |
| 仓库根 | `python -m unittest discover -s tests -v`、`ruff check .` | 核心 186 项通过，Ruff 通过 |
| backend | `.venv\Scripts\pytest -v`、`.venv\Scripts\ruff check .` | 179 项通过，Ruff 通过 |
| frontend | `npm run typecheck`、`npm run lint`、`npm test` | 类型与 ESLint 检查通过，29 个文件共 268 项单测通过 |
| frontend | `npm run build`、`npm run test:e2e` | 生产构建通过，Chromium 44 项通过，含经 Vite 代理的真实后端健康检查 |

后端测试沿用 U1 的虚拟环境与临时库，出现 97 条既有库警告。Vite 提示现有图表分包为 620.15 kB。两份前端校徽与归档 PNG 的 SHA-256 一致。

# StrictMode 实机问题修复补记（2026-12-01）

[UI v2 前端重构 · 任务进度](../../../progress/2026-12-01-001-frontend-redesign.md) · `9ab04e0`

- 组件改动仅限 `CommandPalette.tsx`：`showModal()` / 清理 `close()` 按 `element.open` 幂等执行；`onClose` 仅在 `event.currentTarget.open === false` 时同步外部关闭状态。
- 在 `primitives.test.tsx` 新增一项回归：StrictMode 中通过 Ctrl+K 打开，模拟原生 `close()` 清除 open 后异步派发事件，刷新任务队列后断言弹窗保持打开、输入可用且可过滤；再外部调用 `dialog.close()`，断言仅同步一次 false 并卸载。测试自行恢复 dialog 方法与计时器。
- 先在旧组件上执行该用例，确认因异步事件导致弹窗消失而失败；修复后全量通过。StrictMode 异步事件由单测模拟，现有 Playwright 生产构建回归未增加用例。
- 在 `frontend/` 按顺序执行，全部退出 0：

| 命令 | 结果 |
|---|---|
| `npm run typecheck` | 通过 |
| `npm run lint` | 通过，零警告 |
| `npm test` | 13 个文件、94 项通过，7.67s |
| `npm run build` | 通过，2469 个模块，5.88s；保留既有 charts 分包大小提示 |
| `npm run test:e2e -- --grep-invert 'real FastAPI'` | 11 项通过，31.8s |

未修改后端、SDK、API 契约或 npm 依赖，未执行 git push。

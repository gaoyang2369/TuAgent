# TuAgent 前端诊断工作台

React 19、TypeScript strict、Vite、Tailwind CSS、Zustand、React Router、ECharts、PDF.js。所有业务请求遵循 `../docs/architecture/2026-11-30-009-api-contract.md`，前端不直接访问数据库。

## 本地启动

使用 Node.js 22.12+（本次验证为 24.11.0）：

```powershell
cd frontend
npm ci
npm run dev
```

后端在另一终端从 `backend/` 启动 `uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000`，需先配置业务库和有效的 JWT 密钥。默认 `/api` 经 Vite 转发到 `http://127.0.0.1:8000`，无需跨域配置。

如需独立 API 域名，在前端 `.env.local` 配置 `VITE_API_BASE_URL=https://api.example.com`（仅 origin，不附加 `/api/v1`），并确保后端 CORS 允许实际前端 origin。该变量是构建时公开配置，不能放任何密钥。生产环境优先同源 `/api` 反向代理，且必须关闭 SSE 缓冲。

## 验证

```powershell
npm run typecheck
npm run lint
npm run test
npm run build
```

模拟浏览器回归只需要 Chromium；若运行包含 real FastAPI 的完整集合，还需要正在监听 8000 端口、能访问应用业务库的后端：

```powershell
npx playwright install chromium
npm run test:e2e -- --grep-invert "real FastAPI"
# 包含真实后端健康检查：npm run test:e2e
```

Playwright 自动在 4173 启动和关闭生产预览。一个用例使用真实 FastAPI `/api/v1/health` 验证代理与数据库连通性；其余 UI 用例拦截 API 使用明确标识的测试数据，覆盖工作台、SSE、PDF Range、上传轮询、报告、管理员权限与移动端。不会创建真实账号、上传真实手册或调用付费模型。截图在 `.smoke/`，失败 trace 在 `test-results/`，均不入库。若预览端口已占用，先关闭占用者或更改测试配置，不复用未知服务。

## 实现约定

- `src/api/` 定义资源类型、统一错误、单飞刷新及 SSE 解码。刷新失败清空 Zustand 凭据，路由守卫回到 `/login`。凭据存于当前标签页的 `sessionStorage`；关闭标签页后需重新登录。
- 输入区仅选择目标设备；主对话展示最终回答与正文 ECharts 交互报告（环图、柱图、单轴/双轴趋势）。右侧规划面板默认收起，工具执行时自动展开、运行结束后收起，手动开关优先；历史过程通过「查看过程」打开。已移除 v2 快照、波形和 Trace 组件。
- SSE 用 `fetch` + `ReadableStream`，消费 10 个工具的运行事件与 `plan_update`。停止生成立即中断本地读取并发出独立 abort 请求，随后回读服务端结算；离开工作台也显式取消。意外 EOF 不等同于取消运行，需回读确认状态。
- 历史工具回执按运行、调用 ID 与顺序匹配，规划面板复原步骤。消息表没有耗时字段，不伪造历史毫秒值；详细 Trace 保留在服务端 API。
- 正文手册引用按需打开 PDF 弹窗。PDF.js 直接携带 Bearer 请求在线原件，启用 Range，禁用自动预取。首次用极小 Range 请求经统一客户端验证凭据；之后 Token 更新会重新加载 PDF。长时间阅读后出现加载错误可点击重新加载。
- 手册引用指定版次时精确匹配 `document_number + edition`，跨所有可见列表页查找，优先 ready；省略版次时支持选择可见版次；基线原件不在线时显示引用元信息与上传提示。报告导出在 CORS 未暴露文件名时使用契约规定的 `{record_id}.md`。
- Trace API 支持 `session_id` 服务端过滤，在 Service 层用户隔离条件上叠加会话范围；列表、总数及 Token 汇总一致。工作台不再挂载旧 Trace 瀑布图，也不扫描其他会话历史。
- 页面按路由拆分，ECharts、PDF.js 与 Markdown 分包。图表包体积会触发 Vite 500 kB 提示；当前按需路由加载，后续可继续细分图表依赖。

Phase 5 后端已通过 CORS 暴露 `Content-Disposition`；同源部署由 Nginx 转发，见 [部署说明](../docs/architecture/2026-12-01-001-deployment.md)。

真实验收入口为仓库根目录的 `backend/.venv/Scripts/python.exe deploy/live_acceptance.py --run`，调用 `e2e/live-acceptance.mjs`。它与常规 `test:e2e` 分离，**会创建临时账号、真实上传 PDF，并在模型已配置时产生模型用量**。脚本自动启动生产预览与后端，最后删除临时账号及私有目录并检查端口释放；运行前请阅读部署文档的前置条件。

各专项见 [验收索引](../docs/evidence/README.md)。工作台历史回归见 [v3.1 收尾验收](../docs/evidence/v3.1-refinement/2026-12-01-018-product-v3-1-final-cleanup-verification.md)。历史验证证据见 [Phase 4](../docs/evidence/web-platform/phase-4/2026-12-01-004-phase-4-verification.md) 与 [Phase 5](../docs/evidence/web-platform/phase-5/2026-12-01-005-phase-5-final-acceptance.md)。

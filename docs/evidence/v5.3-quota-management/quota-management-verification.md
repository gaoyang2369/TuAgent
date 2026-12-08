# v5.3 配额与用量管理验收

2026-12-08 从 `dfca600` 开始实施。Stage Q1 在 `03a60b2` 完成后端验证并提交，Stage Q2 在该提交上接入管理后台和个人账户。[实施计划](../../plans/quota-management-plan.md)

## 后端准入与隔离

| 场景 | 实测结果 |
| --- | --- |
| Token 超额后调整限额 | 测试用户累计 15 Token，部署默认上限 12。管理员改为 0 后，余额返回 `null`，再次发起的运行完成。显式传 `null` 恢复 12 后，新运行收到 429 和 `QUOTA_EXCEEDED`。部署默认本身为 0 时也返回无限余额。 |
| 批量读取 | 对含两名用户的分页请求统计实际 SQL，配额覆写和 UTC 当日用量各执行一次带用户 ID 集合的查询。无运行记录的账号得到零用量，其他账号保留各自的用量和覆写。 |
| 按日统计 | 计价测试的 1 次运行累计 15 Token、0.000210 USD。汇总返回账号名、展示名、模型及原有指标。将 Trace 开始时间移至前一天后，该记录仅出现在前一天的汇总中。 |
| 权限 | 工程师请求管理员用户列表、按日汇总或修改他人配额均返回 403。个人配额按登录账号 ID 查询，另一位工程师的已用量为 0。个人资料继续使用原有 Profile 结构。 |

## 前端与浏览器

管理员可配置包括本人在内的账号。测试覆盖 Token 快捷档位、零值、不限额后的默认恢复、并发越界和费用精度。保存失败保留输入，成功后重新读取用户列表和当前所选日期的汇总。账户面板每次打开都会重新读取个人配额。

浏览器用例通过模拟业务 API 完成修改与回读，后台服务测试使用临时 SQLite 与离线模型。Playwright 套件中的健康检查另经 Vite 代理访问本机真实 FastAPI。前端限制自定义 Token 输入为 JavaScript 安全整数，避免提交时舍入。

| 验收画面 | 1280 × 900 | 390 × 844 |
| --- | --- | --- |
| 用户配额与按日用量 | [桌面管理页](quota-admin-1280.png) | [移动管理页](quota-admin-390.png) |
| 配额弹窗 | [桌面配置](quota-modal-1280.png) | [移动配置](quota-modal-390.png) |
| 个人账户额度 | [桌面账户](quota-account-1280.png) | [移动账户](quota-account-390.png) |

各画面截图前均断言 `document.documentElement.scrollWidth - innerWidth === 0`。宽表使用容器内横向滚动。

## 全量验证

| 工作目录 | 命令 | 结果 |
| --- | --- | --- |
| 仓库根 | `python -m unittest discover -s tests -v` | Q1、Q2 各 186 项通过 |
| 仓库根 | `ruff check .` | Q1、Q2 通过 |
| backend | `.venv\Scripts\pytest -v` | Q1、Q2 各 173 项通过 |
| backend | `.venv\Scripts\ruff check .` | Q1、Q2 通过 |
| frontend | `npm run typecheck`、`npm run lint` | 通过 |
| frontend | `npm test` | 28 个测试文件，264 项通过 |
| frontend | `npm run build` | 通过，Vite 提示图表分包 620.15 kB |
| frontend | `npm run test:e2e` | Chromium 全部 42 项通过，含两种宽度的配额流程、工作台 429 提示和真实健康检查 |

后端测试沿用临时库的既有迁移回归，pytest 报告了 Starlette 测试客户端与 Alembic 反射约束的既有警告。两阶段均复用现有依赖和表结构，配额读写只访问应用业务库。

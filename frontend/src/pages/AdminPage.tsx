import { useCallback, useMemo, useState } from "react";
import type { EChartsOption } from "echarts";
import {
  Users,
  MessagesSquare,
  FileCheck2,
  BookOpen,
  Search,
} from "lucide-react";
import { adminApi } from "../api/admin";
import type { Role } from "../api/types";
import { useAuth } from "../store/auth";
import Chart from "../components/Chart";
import {
  Badge,
  Empty,
  ErrorNotice,
  Loading,
  Pagination,
  useAction,
  useAsync,
} from "../components/ui";
const metricNames = {
  run_count: "运行次数",
  total_tokens: "Token 消耗",
  avg_duration_ms: "平均耗时 (ms)",
};
export default function AdminPage() {
  const user = useAuth((s) => s.user)!,
    [q, setQ] = useState(""),
    [page, setPage] = useState(1),
    [revision, setRevision] = useState(0),
    [metric, setMetric] = useState<
      "run_count" | "total_tokens" | "avg_duration_ms"
    >("run_count");
  const overview = useAsync(
      useCallback(() => {
        void revision;
        return adminApi.overview();
      }, [revision]),
    ),
    list = useAsync(
      useCallback(() => {
        void revision;
        return adminApi.users(q, page);
      }, [q, page, revision]),
    ),
    action = useAction();
  const option = useMemo<EChartsOption>(
    () => ({
      color: ["#2563eb"],
      tooltip: { trigger: "axis" },
      grid: { left: 65, right: 25, top: 35, bottom: 35 },
      xAxis: {
        type: "category",
        data: overview.data?.last_7_days.daily.map((d) => d.date) || [],
        boundaryGap: false,
      },
      yAxis: { type: "value", name: metricNames[metric] },
      series: [
        {
          name: metricNames[metric],
          type: "line",
          smooth: true,
          symbolSize: 7,
          data: overview.data?.last_7_days.daily.map((d) => d[metric]) || [],
          areaStyle: { color: "#dbeafe", opacity: 0.55 },
        },
      ],
    }),
    [overview.data, metric],
  );
  return (
    <>
      <header className="page-header">
        <div>
          <span className="eyebrow">PLATFORM ADMINISTRATION</span>
          <h1>管理后台</h1>
          <p>平台使用概览与工程师账号管理。</p>
        </div>
        <Badge>管理员工作空间</Badge>
      </header>
      <div className="page-content">
        <ErrorNotice error={overview.error} />
        {overview.loading && !overview.data && <Loading />}
        <div className="stat-cards">
          {(
            [
              { key: "user_count", label: "平台用户", icon: Users },
              { key: "session_count", label: "诊断会话", icon: MessagesSquare },
              { key: "diagnosis_count", label: "诊断归档", icon: FileCheck2 },
              { key: "manual_count", label: "知识库手册", icon: BookOpen },
            ] as const
          ).map(({ key, label, icon: Icon }) => (
            <div className="stat-card" key={key}>
              <span>
                {label}
                <Icon size={19} />
              </span>
              <strong>{overview.data?.[key].toLocaleString() ?? "—"}</strong>
              <small>平台累计</small>
            </div>
          ))}
        </div>
        <section className="chart-card">
          <div className="section-header">
            <div>
              <h2>近 7 日运行趋势</h2>
              <small>按 UTC 自然日统计 · 无已结束运行时平均耗时留空</small>
            </div>
            <div className="segmented">
              {(["run_count", "total_tokens", "avg_duration_ms"] as const).map(
                (key) => (
                  <button
                    key={key}
                    className={key === metric ? "active" : ""}
                    onClick={() => setMetric(key)}
                  >
                    {metricNames[key]}
                  </button>
                ),
              )}
            </div>
          </div>
          <Chart
            label="平台近七日运行与用量趋势"
            option={option}
            height={300}
          />
        </section>
        <section className="table-card">
          <div className="section-header">
            <h2>用户管理</h2>
            <div className="search-input">
              <Search size={16} />
              <input
                aria-label="搜索用户"
                placeholder="用户名、邮箱或名称"
                maxLength={128}
                value={q}
                onChange={(e) => {
                  setQ(e.target.value);
                  setPage(1);
                }}
              />
            </div>
          </div>
          <ErrorNotice error={list.error || action.error} />
          {list.loading && <Loading />}
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>用户</th>
                  <th>邮箱</th>
                  <th>角色</th>
                  <th>账号状态</th>
                  <th>说明</th>
                </tr>
              </thead>
              <tbody>
                {list.data?.items.map((item) => (
                  <tr key={item.id}>
                    <td>
                      <strong>{item.display_name}</strong>
                      <small>@{item.username}</small>
                    </td>
                    <td>{item.email}</td>
                    <td>
                      <select
                        aria-label={`${item.username} 的角色`}
                        disabled={item.id === user.id || action.busy}
                        value={item.role}
                        onChange={(e) =>
                          void action.run(async () => {
                            await adminApi.update(item.id, {
                              role: e.target.value as Role,
                            });
                            setRevision((v) => v + 1);
                          })
                        }
                      >
                        <option value="engineer">工程师</option>
                        <option value="admin">管理员</option>
                      </select>
                    </td>
                    <td>
                      <button
                        role="switch"
                        aria-checked={item.is_active}
                        aria-label={`${item.username} 启用状态`}
                        className={`toggle ${item.is_active ? "on" : ""}`}
                        disabled={item.id === user.id || action.busy}
                        onClick={() =>
                          void action.run(async () => {
                            await adminApi.update(item.id, {
                              is_active: !item.is_active,
                            });
                            setRevision((v) => v + 1);
                          })
                        }
                      >
                        <span />
                        {item.is_active ? "已启用" : "已停用"}
                      </button>
                    </td>
                    <td>
                      <small>
                        {item.id === user.id
                          ? "当前管理员不可修改自身权限与状态"
                          : "变更即时生效"}
                      </small>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {!list.loading && !list.data?.items.length && (
            <Empty title="未找到匹配用户" />
          )}
          {list.data && (
            <Pagination
              page={page}
              total={list.data.total}
              onChange={setPage}
            />
          )}
        </section>
      </div>
    </>
  );
}

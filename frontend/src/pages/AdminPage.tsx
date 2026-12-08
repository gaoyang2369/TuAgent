import { useSearch } from "../lib/useSearch";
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
import type { ManagedUser, Role } from "../api/types";
import { roleNames, useAuth } from "../store/auth";
import { deviceDisplayName } from "../lib/devices";
import { MONITOR_DEVICES } from "../lib/telemetrySignals";
import Chart from "../components/Chart";
import { TokenQuotaMeter } from "../components/TokenQuotaMeter";
import { DailyUsageSection } from "../components/DailyUsageSection";
import { UserQuotaModal } from "../components/UserQuotaModal";
import { Select } from "../components/primitives";
import {
  Empty,
  ErrorNotice,
  Loading,
  Modal,
  Badge,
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
  const { q, setQ, query, page, setPage } = useSearch();
  const user = useAuth((s) => s.user)!,
    [revision, setRevision] = useState(0),
    [metric, setMetric] = useState<
      "run_count" | "total_tokens" | "avg_duration_ms"
    >("run_count");
  const [editing, setEditing] = useState<ManagedUser>();
  const [quotaUser, setQuotaUser] = useState<ManagedUser>();
  const overview = useAsync(
      useCallback(() => {
        void revision;
        return adminApi.overview();
      }, [revision]),
    ),
    list = useAsync(
      useCallback(() => {
        void revision;
        return adminApi.users(query, page);
      }, [query, page, revision]),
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
      <header className="page-header compact-header">
        <h1>管理后台</h1>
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
        <DailyUsageSection revision={revision} />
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
                  <th>今日配额 / 并发</th>
                  <th>邮箱</th>
                  <th>角色</th>
                  <th>账号状态</th>
                  <th>负责设备</th>
                </tr>
              </thead>
              <tbody>
                {list.data?.items.map((item) => (
                  <tr key={item.id}>
                    <td>
                      <strong>{item.display_name}</strong>
                      <small>@{item.username}</small>
                    </td>
                    <td><div className="quota-cell">
                      <TokenQuotaMeter quota={item.quota} />
                      <small>并发 {item.quota.max_concurrent_runs}
                        {Number(item.quota.daily_cost_limit_usd) > 0 && ` · 上限 ${item.quota.daily_cost_limit_usd} USD`}
                      </small>
                      <div className="quota-controls">
                        <button onClick={() => setQuotaUser(item)} aria-label={`为 ${item.username} 配置配额`}>配置配额</button>
                        {item.quota.is_custom && <Badge>自定义</Badge>}
                        {(item.quota.remaining_tokens === 0 || (item.quota.remaining_cost_usd !== null && Number(item.quota.remaining_cost_usd) === 0))
                          && <Badge tone="red">已用尽</Badge>}
                      </div>
                    </div></td>
                    <td>{item.email}</td>
                    <td>
                      <Select size="sm"
                        aria-label={`${item.username} 的角色`}
                        disabled={item.id === user.id || action.busy}
                        value={item.role}
                        onChange={(value) =>
                          void action.run(async () => {
                            await adminApi.update(item.id, {
                              role: value as Role,
                            });
                            setRevision((v) => v + 1);
                          })
                        }
                        options={Object.entries(roleNames).map(([value, label]) => ({ value, label }))}
                      />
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
                      {item.role === "engineer" ? <div className="assignment-cell">
                        {item.assigned_devices.length ? item.assigned_devices.map((table) =>
                          <Badge key={table}>{deviceDisplayName(table)}</Badge>) : <Badge>未分配</Badge>}
                        <button onClick={() => setEditing(item)} aria-label={`为 ${item.username} 分配设备`}>分配设备</button>
                      </div> : item.role === "guest" ? "全部设备（只读）" : "全部设备"}
                      {item.id === user.id && <small>当前管理员不可修改自身权限与状态</small>}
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
      {editing && <DeviceAssignmentModal user={editing} onClose={() => setEditing(undefined)}
        onSaved={() => { setEditing(undefined); setRevision((value) => value + 1); }} />}
      {quotaUser && list.data && <UserQuotaModal user={quotaUser} defaults={list.data.quota_defaults}
        onClose={() => setQuotaUser(undefined)}
        onSaved={() => { setQuotaUser(undefined); setRevision((value) => value + 1); }} />}
    </>
  );
}

function DeviceAssignmentModal({ user, onClose, onSaved }: {
  user: ManagedUser; onClose: () => void; onSaved: () => void;
}) {
  const [selected, setSelected] = useState(user.assigned_devices);
  const action = useAction();
  return <Modal title={`为 ${user.username} 分配设备`} onClose={() => { if (!action.busy) onClose(); }}>
    <form className="assignment-form" onSubmit={(event) => {
      event.preventDefault();
      if (action.busy) return;
      void action.run(async () => { await adminApi.updateUserDevices(user.id, selected); onSaved(); });
    }}>
      <fieldset disabled={action.busy}><legend>负责设备</legend>
        {MONITOR_DEVICES.map((table, index) => <label className="checkbox-field" key={table}>
          <input type="checkbox" checked={selected.includes(table)} onChange={(event) => {
            const checked = event.target.checked;
            setSelected((values) => checked ? [...values, table] : values.filter((value) => value !== table));
          }} /> DEV-0{index + 1} · {deviceDisplayName(table)}
        </label>)}
      </fieldset>
      <ErrorNotice error={action.error} />
      <button className="primary" type="submit" disabled={action.busy}>{action.busy ? "正在保存…" : "保存分配"}</button>
    </form>
  </Modal>;
}

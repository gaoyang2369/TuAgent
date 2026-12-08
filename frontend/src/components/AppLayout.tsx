import { displayDeviceText } from "../lib/devices";
import { useCallback, useState } from "react";
import {
  Activity,
  BookOpen,
  FileClock,
  ShieldCheck,
  LogOut,
  Cpu,
  Search,
  Plus,
  MessageSquare,
  Gauge,
} from "lucide-react";
import { Navigate, NavLink, Outlet, useNavigate } from "react-router-dom";
import { hasPermission, roleNames, useAuth } from "../store/auth";
import { authApi } from "../api/auth";
import { TokenQuotaMeter } from "./TokenQuotaMeter";
import { Badge, ErrorNotice, Loading, useAction, useAsync } from "./ui";
import { CommandPalette, Popover, type CommandItem } from "./primitives";
import { telemetryApi } from "../api/telemetry";
import { sessionsApi } from "../api/sessions";
import { TelemetryOverviewProvider, telemetryBadge, useTelemetryOverview } from "../lib/telemetryOverview";
export function AppNavigation() {
  const user = useAuth((s) => s.user);
  const overview = useTelemetryOverview();
  const badge = telemetryBadge(overview.data, overview.error);
  return (
    <nav aria-label="主导航">
      <NavLink to="/workspace" title="诊断工作台">
        <Activity aria-hidden="true" />
        <span className="sr-only">诊断工作台</span>
      </NavLink>
      <NavLink to="/monitor" title="实时监控">
        <Gauge aria-hidden="true" />
        <span className="sr-only">实时监控</span>
        {badge && <span className={`monitor-badge ${badge}`} role="status" aria-label={badge === "fault" ? "设备有活跃故障" : "设备有活跃报警"} />}
      </NavLink>
      <NavLink to="/manuals" title="PDF 知识库">
        <BookOpen aria-hidden="true" />
        <span className="sr-only">PDF 知识库</span>
      </NavLink>
      {hasPermission(user, "diagnosis:read_own") && <NavLink to="/reports" title="诊断报告库">
        <FileClock aria-hidden="true" />
        <span className="sr-only">诊断报告库</span>
      </NavLink>}
      {hasPermission(user, "admin:manage") && (
        <NavLink to="/admin" title="管理后台">
          <ShieldCheck aria-hidden="true" />
          <span className="sr-only">管理后台</span>
        </NavLink>
      )}
    </nav>
  );
}
export function AuthGuard({ permission }: { permission?: string }) {
  const { accessToken, user } = useAuth();
  if (!accessToken || !user) return <Navigate to="/login" replace />;
  if (permission && !hasPermission(user, permission))
    return <Navigate to="/workspace" replace />;
  return <Outlet />;
}
export default function AppLayout() {
  const user = useAuth((s) => s.user);
  return user && <LayoutContent key={user.id} />;
}
function LayoutContent() {
  const navigate = useNavigate();
  const [commandsOpen, setCommandsOpen] = useState(false);
  const recent = useAsync(useCallback(() => commandsOpen ? sessionsApi.list("", 1) : Promise.resolve(null), [commandsOpen]));
  const sources = useAsync(useCallback(() => commandsOpen ? telemetryApi.sources() : Promise.resolve(null), [commandsOpen]));
  const user = useAuth((state) => state.user)!,
    action = useAction();
  const token = useAuth((s) => s.accessToken);
  const profile = useAsync(useCallback(async () => {
    const current = await authApi.me();
    const auth = useAuth.getState();
    if (auth.accessToken === token && auth.user?.id === current.id) auth.setUser(current);
    return current;
  }, [token]));
  const commands: CommandItem[] = [
    { id: "workspace", label: "诊断工作台", group: "导航", icon: <Activity />, onSelect: () => { void navigate("/workspace"); } },
    { id: "monitor", label: "实时监控", group: "导航", icon: <Gauge />, onSelect: () => { void navigate("/monitor"); } },
    { id: "manuals", label: "PDF 知识库", group: "导航", icon: <BookOpen />, onSelect: () => { void navigate("/manuals"); } },
    ...(hasPermission(user, "diagnosis:read_own") ? [{ id: "reports", label: "诊断报告库", group: "导航", icon: <FileClock />, onSelect: () => { void navigate("/reports"); } }] : []),
    ...(hasPermission(user, "admin:manage") ? [{ id: "admin", label: "管理后台", group: "导航", icon: <ShieldCheck />, onSelect: () => { void navigate("/admin"); } }] : []),
    { id: "create", label: "新建诊断会话", group: "操作", icon: <Plus />, onSelect: () => {
      void navigate("/workspace", { state: { newDraft: true } });
    } },
    ...(recent.data?.items ?? []).map((session) => ({ id: `session-${session.id}`, label: displayDeviceText(session.title || "未命名会话", sources.data?.items),
      group: "最近会话", icon: <MessageSquare />, onSelect: () => { void navigate(`/workspace?session=${encodeURIComponent(session.id)}`); } })),
  ];
  return (
    <TelemetryOverviewProvider key={JSON.stringify([user.id, user.role, user.allowed_sources])}><div className="app-shell">
      <aside className="app-sidebar">
        <NavLink to="/workspace" className="brand" aria-label="TuAgent" title="TuAgent">
          <span className="brand-icon">
            <Cpu size={22} aria-hidden="true" />
          </span>
        </NavLink>
        <AppNavigation />
        <div className="sidebar-bottom">
          <button className="command-trigger" aria-label="快捷命令" title="快捷命令 (Ctrl+K)" onClick={() => setCommandsOpen(true)}><Search size={18} /></button>
          <Popover align="start" trigger={(props) =>
            <button {...props} className="avatar" aria-label="账户信息" title="账户信息">
              {user.display_name.slice(0, 1)}
            </button>}>
            <div className="account-popover">
              <div className="account-heading">
                <strong>{user.display_name}</strong>
                <Badge>{roleNames[user.role]}</Badge>
              </div>
              <small>@{user.username}</small>
              <div className="side-stats tabular-nums">
                <span>我的会话<strong>{profile.data?.stats.session_count ?? "—"}</strong></span>
                <span>诊断归档<strong>{profile.data?.stats.diagnosis_record_count ?? "—"}</strong></span>
              </div>
              <ErrorNotice error={profile.error} />
              <AccountQuota />
            </div>
          </Popover>
            <button
              className="logout-button"
              aria-label="退出登录"
              title="退出登录"
              disabled={action.busy}
              onClick={() =>
                void action.run(async () => {
                  const token = useAuth.getState().refreshToken;
                  if (token) await authApi.logout(token);
                  useAuth.getState().clear();
                })
              }
            >
              <LogOut size={18} />
            </button>
        </div>
      </aside>
      <main className="app-main">
        <ErrorNotice error={action.error} />
        {profile.error ? <><ErrorNotice error={profile.error} /><button onClick={profile.reload}>重新读取账号权限</button></>
          : profile.data && user.permissions ? <Outlet /> : <Loading text="正在读取账号权限…" />}
      </main>
      <CommandPalette open={commandsOpen} onOpenChange={setCommandsOpen} items={commands}
        loading={recent.loading} error={recent.error ? "最近会话加载失败，可重新打开重试。" : undefined} />
    </div></TelemetryOverviewProvider>
  );
}

function AccountQuota() {
  const { data, error, loading } = useAsync(authApi.quota);
  return <div className="account-quota">
    <h3>今日 Token 额度</h3>
    {loading && <Loading text="正在读取额度…" />}
    <ErrorNotice error={error} />
    {data && <>
      <TokenQuotaMeter quota={data} />
      {data.remaining_tokens !== null && data.remaining_tokens > 0 &&
        <small>剩余 {data.remaining_tokens.toLocaleString("zh-CN")} Token</small>}
      {(data.remaining_tokens === 0 || (data.remaining_cost_usd !== null && Number(data.remaining_cost_usd) === 0)) &&
        <small className="quota-exhausted">今日{data.remaining_tokens === 0 ? "Token" : "费用"}配额已用尽，UTC 次日重置或联系管理员提额。</small>}
    </>}
  </div>;
}

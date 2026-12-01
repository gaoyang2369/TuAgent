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
import { useAuth } from "../store/auth";
import { authApi } from "../api/auth";
import { Badge, ErrorNotice, useAction, useAsync } from "./ui";
import type { Role } from "../api/types";
import { CommandPalette, Popover, type CommandItem } from "./primitives";
import { telemetryApi } from "../api/telemetry";
import { sessionsApi } from "../api/sessions";
import { TelemetryOverviewProvider, telemetryBadge, useTelemetryOverview } from "../lib/telemetryOverview";
export function AppNavigation({ role }: { role: Role }) {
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
      <NavLink to="/reports" title="诊断报告库">
        <FileClock aria-hidden="true" />
        <span className="sr-only">诊断报告库</span>
      </NavLink>
      {role === "admin" && (
        <NavLink to="/admin" title="管理后台">
          <ShieldCheck aria-hidden="true" />
          <span className="sr-only">管理后台</span>
        </NavLink>
      )}
    </nav>
  );
}
export function AuthGuard({ admin = false }: { admin?: boolean }) {
  const { accessToken, user } = useAuth();
  if (!accessToken || !user) return <Navigate to="/login" replace />;
  if (admin && user.role !== "admin")
    return <Navigate to="/workspace" replace />;
  return <Outlet />;
}
export default function AppLayout() {
  return <TelemetryOverviewProvider><LayoutContent /></TelemetryOverviewProvider>;
}
function LayoutContent() {
  const navigate = useNavigate();
  const [commandsOpen, setCommandsOpen] = useState(false);
  const recent = useAsync(useCallback(() => commandsOpen ? sessionsApi.list("", 1) : Promise.resolve(null), [commandsOpen]));
  const sources = useAsync(useCallback(() => commandsOpen ? telemetryApi.sources() : Promise.resolve(null), [commandsOpen]));
  const user = useAuth((state) => state.user)!,
    action = useAction();
  const profile = useAsync(
    useCallback(async () => {
      const p = await authApi.me();
      useAuth.getState().setUser(p);
      return p;
    }, []),
  );
  const commands: CommandItem[] = [
    { id: "workspace", label: "诊断工作台", group: "导航", icon: <Activity />, onSelect: () => { void navigate("/workspace"); } },
    { id: "monitor", label: "实时监控", group: "导航", icon: <Gauge />, onSelect: () => { void navigate("/monitor"); } },
    { id: "manuals", label: "PDF 知识库", group: "导航", icon: <BookOpen />, onSelect: () => { void navigate("/manuals"); } },
    { id: "reports", label: "诊断报告库", group: "导航", icon: <FileClock />, onSelect: () => { void navigate("/reports"); } },
    ...(user.role === "admin" ? [{ id: "admin", label: "管理后台", group: "导航", icon: <ShieldCheck />, onSelect: () => { void navigate("/admin"); } }] : []),
    { id: "create", label: "新建诊断会话", group: "操作", icon: <Plus />, onSelect: async () => {
      const session = await sessionsApi.create();
      await navigate(`/workspace?session=${encodeURIComponent(session.id)}`, { state: { refreshSessions: session.id } });
    } },
    ...(recent.data?.items ?? []).map((session) => ({ id: `session-${session.id}`, label: displayDeviceText(session.title || "未命名会话", sources.data?.items),
      group: "最近会话", icon: <MessageSquare />, onSelect: () => { void navigate(`/workspace?session=${encodeURIComponent(session.id)}`); } })),
  ];
  return (
    <div className="app-shell">
      <aside className="app-sidebar">
        <NavLink to="/workspace" className="brand" aria-label="TuAgent" title="TuAgent">
          <span className="brand-icon">
            <Cpu size={22} aria-hidden="true" />
          </span>
        </NavLink>
        <AppNavigation role={user.role} />
        <div className="sidebar-bottom">
          <button className="command-trigger" aria-label="快捷命令" title="快捷命令 (Ctrl+K)" onClick={() => setCommandsOpen(true)}><Search size={18} /></button>
          <Popover align="start" trigger={(props) =>
            <button {...props} className="avatar" aria-label="账户信息" title="账户信息">
              {user.display_name.slice(0, 1)}
            </button>}>
            <div className="account-popover">
              <div className="account-heading">
                <strong>{user.display_name}</strong>
                <Badge>{user.role === "admin" ? "管理员" : "工程师"}</Badge>
              </div>
              <small>@{user.username}</small>
              <div className="side-stats tabular-nums">
                <span>我的会话<strong>{profile.data?.stats.session_count ?? "—"}</strong></span>
                <span>诊断归档<strong>{profile.data?.stats.diagnosis_record_count ?? "—"}</strong></span>
              </div>
              <ErrorNotice error={profile.error} />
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
        <Outlet />
      </main>
      <CommandPalette open={commandsOpen} onOpenChange={setCommandsOpen} items={commands}
        loading={recent.loading} error={recent.error ? "最近会话加载失败，可重新打开重试。" : undefined} />
    </div>
  );
}

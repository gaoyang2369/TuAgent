import { useCallback } from "react";
import {
  Activity,
  BookOpen,
  FileClock,
  ShieldCheck,
  LogOut,
  Cpu,
} from "lucide-react";
import { Navigate, NavLink, Outlet } from "react-router-dom";
import { useAuth } from "../store/auth";
import { authApi } from "../api/auth";
import { Badge, ErrorNotice, useAction, useAsync } from "./ui";
import type { Role } from "../api/types";
import { Popover } from "./primitives";
export function AppNavigation({ role }: { role: Role }) {
  return (
    <nav aria-label="主导航">
      <NavLink to="/workspace" title="诊断工作台">
        <Activity aria-hidden="true" />
        <span className="sr-only">诊断工作台</span>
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
  const user = useAuth((state) => state.user)!,
    action = useAction();
  const profile = useAsync(
    useCallback(async () => {
      const p = await authApi.me();
      useAuth.getState().setUser(p);
      return p;
    }, []),
  );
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
    </div>
  );
}

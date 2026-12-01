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
export function AppNavigation({ role }: { role: Role }) {
  return (
    <nav aria-label="主导航">
      <NavLink to="/workspace">
        <Activity />
        诊断工作台
      </NavLink>
      <NavLink to="/manuals">
        <BookOpen />
        PDF 知识库
      </NavLink>
      <NavLink to="/reports">
        <FileClock />
        诊断报告库
      </NavLink>
      {role === "admin" && (
        <NavLink to="/admin">
          <ShieldCheck />
          管理后台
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
        <NavLink to="/workspace" className="brand">
          <span className="brand-icon">
            <Cpu size={24} />
          </span>
          <span>
            TuAgent<small>INDUSTRIAL INTELLIGENCE</small>
          </span>
        </NavLink>
        <div className="nav-label">工作空间</div>
        <AppNavigation role={user.role} />
        <div className="sidebar-bottom">
          <div className="side-stats">
            <span>
              我的会话
              <strong>{profile.data?.stats.session_count ?? "—"}</strong>
            </span>
            <span>
              诊断归档
              <strong>
                {profile.data?.stats.diagnosis_record_count ?? "—"}
              </strong>
            </span>
          </div>
          <ErrorNotice error={profile.error || action.error} />
          <div className="account">
            <span className="avatar">{user.display_name.slice(0, 1)}</span>
            <div>
              <strong>{user.display_name}</strong>
              <Badge>{user.role === "admin" ? "管理员" : "工程师"}</Badge>
            </div>
            <button
              aria-label="退出登录"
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
        </div>
      </aside>
      <main className="app-main">
        <Outlet />
      </main>
    </div>
  );
}

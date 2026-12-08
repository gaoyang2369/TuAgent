import { StrictMode, Suspense, lazy } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import AppLayout, { AuthGuard } from "./components/AppLayout";
import ErrorBoundary from "./components/ErrorBoundary";
import { Loading } from "./components/ui";
import "./styles.css";
const LoginPage = lazy(() => import("./pages/LoginPage"));
const WorkspacePage = lazy(() => import("./pages/WorkspacePage"));
const ManualsPage = lazy(() => import("./pages/ManualsPage"));
const ReportsPage = lazy(() => import("./pages/ReportsPage"));
const AdminPage = lazy(() => import("./pages/AdminPage"));
const MonitorPage = lazy(() => import("./pages/MonitorPage"));
createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ErrorBoundary>
    <BrowserRouter>
      <Suspense fallback={<Loading text="正在打开工作台…" />}>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route element={<AuthGuard />}>
            <Route element={<AppLayout />}>
              <Route path="/workspace" element={<WorkspacePage />} />
              <Route path="/monitor" element={<MonitorPage />} />
              <Route path="/manuals" element={<ManualsPage />} />
              <Route element={<AuthGuard permission="diagnosis:read_own" />}>
                <Route path="/reports" element={<ReportsPage />} />
              </Route>
              <Route element={<AuthGuard permission="admin:manage" />}>
                <Route path="/admin" element={<AdminPage />} />
              </Route>
            </Route>
          </Route>
          <Route path="*" element={<Navigate to="/workspace" replace />} />
        </Routes>
      </Suspense>
    </BrowserRouter>
    </ErrorBoundary>
  </StrictMode>,
);

import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it } from "vitest";
import { AppNavigation, AuthGuard } from "../AppLayout";
import { tokens } from "../../test/fixtures";
import { useAuth } from "../../store/auth";
beforeEach(() => useAuth.getState().setTokens(tokens));
describe("permissions", () => {
  it("hides the administrator navigation for engineers", () => {
    render(
      <MemoryRouter>
        <AppNavigation role="engineer" />
      </MemoryRouter>,
    );
    expect(screen.queryByText("管理后台")).not.toBeInTheDocument();
    expect(screen.getByText("诊断工作台")).toBeInTheDocument();
  });
  it("redirects direct administrator routes and expired sessions", () => {
    const view = render(
      <MemoryRouter initialEntries={["/admin"]}>
        <Routes>
          <Route element={<AuthGuard admin />}>
            <Route path="/admin" element={<p>机密管理页</p>} />
          </Route>
          <Route path="/workspace" element={<p>安全工作台</p>} />
        </Routes>
      </MemoryRouter>,
    );
    expect(screen.getByText("安全工作台")).toBeInTheDocument();
    view.unmount();
    useAuth.getState().clear();
    render(
      <MemoryRouter initialEntries={["/workspace"]}>
        <Routes>
          <Route element={<AuthGuard />}>
            <Route path="/workspace" element={<p>工作台</p>} />
          </Route>
          <Route path="/login" element={<p>请登录</p>} />
        </Routes>
      </MemoryRouter>,
    );
    expect(screen.getByText("请登录")).toBeInTheDocument();
  });
});

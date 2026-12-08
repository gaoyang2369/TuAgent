import { create } from "zustand";
import { persist } from "zustand/middleware";
import type { DeviceAccess, Role, TokenPair, User } from "../api/types";
type CurrentUser = User & Partial<DeviceAccess>;
export const roleNames: Record<Role, string> = { guest: "游客", engineer: "工程师", admin: "管理员" };
export function hasPermission(user: CurrentUser | null, capability: string) {
  return user?.permissions?.includes(capability) === true;
}

interface AuthState {
  accessToken: string | null;
  refreshToken: string | null;
  user: CurrentUser | null;
  setTokens: (pair: TokenPair) => void;
  setUser: (user: CurrentUser) => void;
  clear: () => void;
}
export const useAuth = create<AuthState>()(
  persist(
    (set) => ({
      accessToken: null,
      refreshToken: null,
      user: null,
      setTokens: (p) =>
        set((state) => ({
          accessToken: p.access_token,
          refreshToken: p.refresh_token,
          user: state.user?.id === p.user.id && state.user.role === p.user.role
            ? { ...state.user, ...p.user } : p.user,
        })),
      setUser: (user) => set({ user }),
      clear: () => set({ accessToken: null, refreshToken: null, user: null }),
    }),
    {
      name: "tuagent-auth",
      storage: {
        getItem: (key) => {
          const raw = sessionStorage.getItem(key);
          try {
            return raw ? JSON.parse(raw) : null;
          } catch {
            return null;
          }
        },
        setItem: (key, value) =>
          sessionStorage.setItem(key, JSON.stringify(value)),
        removeItem: (key) => sessionStorage.removeItem(key),
      },
    },
  ),
);

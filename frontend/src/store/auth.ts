import { create } from "zustand";
import { persist } from "zustand/middleware";
import type { TokenPair, User } from "../api/types";
interface AuthState {
  accessToken: string | null;
  refreshToken: string | null;
  user: User | null;
  setTokens: (pair: TokenPair) => void;
  setUser: (user: User) => void;
  clear: () => void;
}
export const useAuth = create<AuthState>()(
  persist(
    (set) => ({
      accessToken: null,
      refreshToken: null,
      user: null,
      setTokens: (p) =>
        set({
          accessToken: p.access_token,
          refreshToken: p.refresh_token,
          user: p.user,
        }),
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

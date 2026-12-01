import { api, json } from "./client";
import type { Profile, TokenPair, User } from "./types";
export const authApi = {
  login: (username: string, password: string) =>
    api<TokenPair>("/auth/login", json("POST", { username, password }), false),
  register: (data: {
    username: string;
    email: string;
    password: string;
    display_name: string;
  }) => api<User>("/auth/register", json("POST", data), false),
  me: () => api<Profile>("/users/me"),
  logout: (refresh_token: string) =>
    api<void>("/auth/logout", json("POST", { refresh_token })),
};

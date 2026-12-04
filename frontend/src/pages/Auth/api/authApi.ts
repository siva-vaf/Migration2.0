import { backendHttpClient } from "../../../lib/backendHttpClient";
import type { AuthProviders, LoginFields, RegisterFields, TokenResponse, User } from "../types/authTypes";

const BASE = "/api/auth";

export const authApi = {
  providers: () => backendHttpClient.get<AuthProviders>(`${BASE}/providers`),
  login: (fields: LoginFields) => backendHttpClient.post<TokenResponse>(`${BASE}/login`, fields),
  register: (fields: RegisterFields) => backendHttpClient.post<TokenResponse>(`${BASE}/register`, fields),
  me: () => backendHttpClient.get<User>(`${BASE}/me`),
  updateProfile: (patch: { full_name?: string; role?: string; email?: string }) =>
    backendHttpClient.patch<User>(`${BASE}/me`, patch),
  changePassword: (current_password: string, new_password: string) =>
    backendHttpClient.post<void>(`${BASE}/change-password`, { current_password, new_password }),
  /** Full-page navigation target that starts GitHub sign-in. */
  githubLoginUrl: () => backendHttpClient.url(`${BASE}/github/login`),
};

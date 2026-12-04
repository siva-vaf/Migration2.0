// The signed-in user and their login token (kept in localStorage so a reload stays signed in).
import { create } from "zustand";
import { persist } from "zustand/middleware";
import type { User } from "../pages/Auth/types/authTypes";

interface AuthState {
  token: string | null;
  expiresAt: string | null;
  user: User | null;
  setSession: (token: string, expiresAt: string | null, user: User | null) => void;
  setUser: (user: User) => void;
  signOut: () => void;
}

export const useAuthStore = create<AuthState>()(
  persist(
    (set) => ({
      token: null,
      expiresAt: null,
      user: null,
      setSession: (token, expiresAt, user) => set({ token, expiresAt, user }),
      setUser: (user) => set({ user }),
      signOut: () => set({ token: null, expiresAt: null, user: null }),
    }),
    { name: "migration2-auth" }
  )
);

/** True while a token exists and has not expired. */
export function hasValidSession(state: Pick<AuthState, "token" | "expiresAt">): boolean {
  if (!state.token) return false;
  return !state.expiresAt || new Date(state.expiresAt).getTime() > Date.now();
}

/**
 * Authentication state for the whole app.
 *
 * The token is the source of truth; the profile is always re-read from the API
 * rather than trusted from storage, so a revoked membership or a stale role is
 * reflected the next time the app loads.
 */

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { ApiError, api, tokenStore } from "../services/api";
import type { MeResponse } from "../types";

interface AuthState {
  status: "loading" | "anonymous" | "needs_organization" | "ready";
  me: MeResponse | null;
  error: string | null;
  signIn: (email: string, password: string) => Promise<void>;
  chooseOrganization: (organizationId: string) => Promise<void>;
  signOut: () => void;
  refresh: () => Promise<void>;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<MeResponse | null>(null);
  const [status, setStatus] = useState<AuthState["status"]>("loading");
  const [error, setError] = useState<string | null>(null);

  const loadProfile = useCallback(async () => {
    if (!tokenStore.get()) {
      setMe(null);
      setStatus("anonymous");
      return;
    }
    try {
      const profile = await api.me();
      setMe(profile);
      setStatus(profile.active_organization_id ? "ready" : "needs_organization");
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 401) {
        tokenStore.clear();
        setMe(null);
        setStatus("anonymous");
        return;
      }
      setError(caught instanceof Error ? caught.message : "Could not reach the API.");
      setStatus("anonymous");
    }
  }, []);

  useEffect(() => {
    void loadProfile();
  }, [loadProfile]);

  const signIn = useCallback(
    async (email: string, password: string) => {
      setError(null);
      const token = await api.login(email, password);
      tokenStore.set(token.access_token);
      await loadProfile();
    },
    [loadProfile],
  );

  const chooseOrganization = useCallback(
    async (organizationId: string) => {
      setError(null);
      const token = await api.selectOrganization(organizationId);
      tokenStore.set(token.access_token);
      await loadProfile();
    },
    [loadProfile],
  );

  const signOut = useCallback(() => {
    tokenStore.clear();
    setMe(null);
    setStatus("anonymous");
  }, []);

  const value = useMemo<AuthState>(
    () => ({ status, me, error, signIn, chooseOrganization, signOut, refresh: loadProfile }),
    [status, me, error, signIn, chooseOrganization, signOut, loadProfile],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const context = useContext(AuthContext);
  if (!context) throw new Error("useAuth must be used inside AuthProvider");
  return context;
}

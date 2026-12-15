"use client";

import Keycloak from "keycloak-js";
import { createContext, ReactNode, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";

type AuthContextValue = {
  ready: boolean;
  authenticated: boolean;
  subject: string | null;
  username: string | null;
  email: string | null;
  emailVerified: boolean;
  error: string | null;
  login: () => void;
  register: () => void;
  logout: () => void;
  getAccessToken: (options?: { forceRefresh?: boolean }) => Promise<string | null>;
};

const AuthContext = createContext<AuthContextValue | null>(null);
const OIDC_URL = process.env.NEXT_PUBLIC_OIDC_URL ?? "http://localhost:8088";
const OIDC_REALM = process.env.NEXT_PUBLIC_OIDC_REALM ?? "byoc-local";
const OIDC_CLIENT_ID = process.env.NEXT_PUBLIC_OIDC_CLIENT_ID ?? "byoc-dashboard";

export function AuthProvider({ children }: { children: ReactNode }) {
  const keycloakRef = useRef<Keycloak | null>(null);
  const [ready, setReady] = useState(false);
  const [authenticated, setAuthenticated] = useState(false);
  const [subject, setSubject] = useState<string | null>(null);
  const [username, setUsername] = useState<string | null>(null);
  const [email, setEmail] = useState<string | null>(null);
  const [emailVerified, setEmailVerified] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const syncIdentity = useCallback((client: Keycloak) => {
    setAuthenticated(Boolean(client.authenticated));
    setSubject(client.tokenParsed?.sub ?? null);
    setUsername(client.tokenParsed?.preferred_username ?? null);
    setEmail(client.tokenParsed?.email ?? null);
    setEmailVerified(client.tokenParsed?.email_verified === true);
  }, []);

  useEffect(() => {
    let mounted = true;
    const client = new Keycloak({ url: OIDC_URL, realm: OIDC_REALM, clientId: OIDC_CLIENT_ID });
    keycloakRef.current = client;
    client.onAuthSuccess = () => { if (mounted) syncIdentity(client); };
    client.onAuthRefreshSuccess = () => { if (mounted) syncIdentity(client); };
    client.onAuthLogout = () => {
      if (mounted) {
        setAuthenticated(false); setSubject(null); setUsername(null); setEmail(null); setEmailVerified(false);
      }
    };
    client.onTokenExpired = async () => {
      try { await client.updateToken(30); if (mounted) syncIdentity(client); }
      catch {
        if (mounted) {
          setAuthenticated(false); setSubject(null); setUsername(null); setEmail(null); setEmailVerified(false);
          setError("Your session expired. Please sign in again.");
        }
      }
    };
    client.init({
      onLoad: "check-sso", pkceMethod: "S256", checkLoginIframe: false,
      silentCheckSsoRedirectUri: `${window.location.origin}/silent-check-sso.html`,
      scope: "openid profile email",
    }).then((isAuthenticated) => {
      if (!mounted) return;
      syncIdentity(client); setAuthenticated(isAuthenticated); setReady(true);
    }).catch(() => {
      if (!mounted) return;
      setError("The local identity service is unavailable. Start the development stack and refresh."); setReady(true);
    });
    return () => { mounted = false; keycloakRef.current = null; };
  }, [syncIdentity]);

  const login = useCallback(() => { void keycloakRef.current?.login({ redirectUri: `${window.location.origin}/console/overview` }); }, []);
  const register = useCallback(() => { void keycloakRef.current?.register({ redirectUri: `${window.location.origin}/console/overview` }); }, []);
  const logout = useCallback(() => { void keycloakRef.current?.logout({ redirectUri: window.location.origin }); }, []);
  const getAccessToken = useCallback(async (options?: { forceRefresh?: boolean }) => {
    const client = keycloakRef.current;
    if (!client?.authenticated) return null;
    try {
      await client.updateToken(options?.forceRefresh ? -1 : 30);
      return client.token ?? null;
    } catch {
      client.clearToken();
      setAuthenticated(false); setSubject(null); setUsername(null); setEmail(null); setEmailVerified(false);
      setError("Your sign-in session could not be refreshed. Please sign in again.");
      return null;
    }
  }, []);

  const value = useMemo<AuthContextValue>(() => ({
    ready, authenticated, subject, username, email, emailVerified, error, login, register, logout, getAccessToken,
  }), [ready, authenticated, subject, username, email, emailVerified, error, login, register, logout, getAccessToken]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const value = useContext(AuthContext);
  if (!value) throw new Error("useAuth must be used inside AuthProvider");
  return value;
}

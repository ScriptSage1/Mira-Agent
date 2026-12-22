import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { ApiError, get, post, setTabRole } from "./api";
import type { AppConfig, User } from "./types";

interface AuthState {
  user: User | null;
  config: AppConfig | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  register: (name: string, email: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
}

const Ctx = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const signedIn = useCallback((u: User) => {
    setTabRole(u.role);
    setUser(u);
  }, []);
  const [config, setConfig] = useState<AppConfig | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    Promise.all([
      get<AppConfig>("/auth/config").then(setConfig).catch(() => setConfig(null)),
      get<{ user: User }>("/auth/me")
        .then((r) => signedIn(r.user))
        .catch((e) => {
          if (!(e instanceof ApiError && e.status === 401)) console.error(e);
          setUser(null);
        }),
    ]).finally(() => setLoading(false));
  }, [signedIn]);

  const login = useCallback(async (email: string, password: string) => {
    const r = await post<{ user: User }>("/auth/login", { email, password });
    signedIn(r.user);
  }, [signedIn]);
  const register = useCallback(async (name: string, email: string, password: string) => {
    const r = await post<{ user: User }>("/auth/register", { name, email, password });
    signedIn(r.user);
  }, [signedIn]);
  const logout = useCallback(async () => {
    await post("/auth/logout").catch(() => undefined);
    setUser(null);
  }, []);

  return <Ctx.Provider value={{ user, config, loading, login, register, logout }}>{children}</Ctx.Provider>;
}

export function useAuth(): AuthState {
  const v = useContext(Ctx);
  if (!v) throw new Error("useAuth outside AuthProvider");
  return v;
}

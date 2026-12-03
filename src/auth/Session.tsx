import { createContext, useContext, useEffect, useState } from 'react';
import type { ReactNode } from 'react';
import { ApiError, apiRequest } from '../lib/api';

export type Role = 'administrator' | 'assessor';
export type User = { id: string; login_id: string; full_name: string; role: Role };
type Session = { user: User; expires_at: string };
type SessionContext = {
  user: User | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
};

const Context = createContext<SessionContext | null>(null);
export const dashboardPath = (role: Role) => role === 'administrator' ? '/admin/dashboard' : '/assessor/dashboard';

export function SessionProvider({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<Session | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const controller = new AbortController();
    apiRequest<Session>('/auth/me', { signal: controller.signal })
      .then(value => { if (!controller.signal.aborted) setSession(value); })
      .catch(() => { if (!controller.signal.aborted) setSession(null); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    const end = () => setSession(null);
    window.addEventListener('pp-session-ended', end);
    return () => { controller.abort(); window.removeEventListener('pp-session-ended', end); };
  }, []);

  useEffect(() => {
    if (!session) return;
    const end = () => setSession(null);
    const timer = window.setTimeout(end, Math.max(0, Date.parse(session.expires_at) - Date.now()));
    const controller = new AbortController();
    const recheck = () => {
      apiRequest<Session>('/auth/me', { signal: controller.signal }).then(current => {
        if (current.user.id !== session.user.id || current.expires_at !== session.expires_at) end();
      }).catch(error => { if (error instanceof ApiError && error.status === 401) end(); });
    };
    window.addEventListener('focus', recheck);
    window.addEventListener('pageshow', recheck);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
      window.removeEventListener('focus', recheck);
      window.removeEventListener('pageshow', recheck);
    };
  }, [session]);

  async function login(email: string, password: string) {
    setSession(await apiRequest<Session>('/auth/login', {
      method: 'POST', body: JSON.stringify({ email, password }),
    }));
  }

  async function logout() {
    await apiRequest<void>('/auth/logout', { method: 'POST' });
    setSession(null);
  }

  return <Context.Provider value={{ user: session?.user ?? null, loading, login, logout }}>{children}</Context.Provider>;
}

export function useSession() {
  const value = useContext(Context);
  if (!value) throw new Error('SessionProvider is required.');
  return value;
}

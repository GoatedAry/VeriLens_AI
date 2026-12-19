import { createClient, type SupabaseClient } from '@supabase/supabase-js';
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react';
import { apiClient } from '../api/client';
import type { MeResponse } from '../types/api';

const SUPABASE_URL = import.meta.env.VITE_SUPABASE_URL as string | undefined;
const SUPABASE_ANON_KEY = import.meta.env.VITE_SUPABASE_PUBLISHABLE_KEY as string | undefined;
const APP_MODE = ((import.meta.env.VITE_APP_MODE as string | undefined) || 'demo') as 'demo' | 'live';
const TOKEN_STORAGE_KEY = 'verilens_access_token';

interface AuthContextValue {
  token: string | null;
  user: MeResponse | null;
  loading: boolean;
  appMode: 'demo' | 'live';
  supabaseConfigured: boolean;
  loginDemo: (userId: string, displayName: string) => Promise<void>;
  loginWithSupabase: (email: string, password: string) => Promise<void>;
  registerWithSupabase: (email: string, password: string) => Promise<string>;
  resetPasswordWithSupabase: (email: string) => Promise<string>;
  logout: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [token, setToken] = useState<string | null>(() =>
    sessionStorage.getItem(TOKEN_STORAGE_KEY),
  );
  const [user, setUser] = useState<MeResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(Boolean(sessionStorage.getItem(TOKEN_STORAGE_KEY)));

  const supabase: SupabaseClient | null = useMemo(() => {
    if (SUPABASE_URL && SUPABASE_ANON_KEY) {
      return createClient(SUPABASE_URL, SUPABASE_ANON_KEY);
    }
    return null;
  }, []);

  useEffect(() => {
    let active = true;
    if (!token) {
      setUser(null);
      setLoading(false);
      return;
    }
    setLoading(true);
    apiClient
      .getMe(token)
      .then((me) => {
        if (active) setUser(me);
      })
      .catch(() => {
        if (active) {
          sessionStorage.removeItem(TOKEN_STORAGE_KEY);
          setToken(null);
          setUser(null);
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [token]);

  const loginDemo = useCallback(async (userId: string, displayName: string) => {
    const res = await apiClient.demoLogin(userId, displayName);
    sessionStorage.setItem(TOKEN_STORAGE_KEY, res.access_token);
    setToken(res.access_token);
    setUser(res.user);
  }, []);

  const loginWithSupabase = useCallback(
    async (email: string, password: string) => {
      if (!supabase) {
        throw new Error('Supabase Auth is not configured in this environment.');
      }
      const { data, error } = await supabase.auth.signInWithPassword({ email, password });
      if (error || !data.session?.access_token) {
        throw new Error(error?.message || 'Sign in failed.');
      }
      sessionStorage.setItem(TOKEN_STORAGE_KEY, data.session.access_token);
      setToken(data.session.access_token);
    },
    [supabase],
  );

  const registerWithSupabase = useCallback(
    async (email: string, password: string): Promise<string> => {
      if (!supabase) {
        throw new Error('Supabase Auth is not configured in this environment.');
      }
      const { data, error } = await supabase.auth.signUp({ email, password });
      if (error) {
        throw new Error(error.message);
      }
      if (data.session?.access_token) {
        sessionStorage.setItem(TOKEN_STORAGE_KEY, data.session.access_token);
        setToken(data.session.access_token);
        return 'Account created and signed in.';
      }
      return 'Registration submitted. Check your inbox to confirm your email before signing in.';
    },
    [supabase],
  );

  const resetPasswordWithSupabase = useCallback(
    async (email: string): Promise<string> => {
      if (!supabase) {
        throw new Error('Supabase Auth is not configured in this environment.');
      }
      const { error } = await supabase.auth.resetPasswordForEmail(email, {
        redirectTo: `${window.location.origin}/login`,
      });
      if (error) {
        throw new Error(error.message);
      }
      return 'Password reset instructions sent if the account exists.';
    },
    [supabase],
  );

  const logout = useCallback(async () => {
    if (supabase) {
      await supabase.auth.signOut();
    }
    sessionStorage.removeItem(TOKEN_STORAGE_KEY);
    setToken(null);
    setUser(null);
  }, [supabase]);

  const value = useMemo<AuthContextValue>(
    () => ({
      token,
      user,
      loading,
      appMode: user?.mode || APP_MODE,
      supabaseConfigured: Boolean(supabase),
      loginDemo,
      loginWithSupabase,
      registerWithSupabase,
      resetPasswordWithSupabase,
      logout,
    }),
    [
      token,
      user,
      loading,
      supabase,
      loginDemo,
      loginWithSupabase,
      registerWithSupabase,
      resetPasswordWithSupabase,
      logout,
    ],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

// eslint-disable-next-line react-refresh/only-export-components
export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error('useAuth must be used inside AuthProvider.');
  }
  return ctx;
}

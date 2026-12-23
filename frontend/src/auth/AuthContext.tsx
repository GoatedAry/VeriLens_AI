import { createClient, type Session, type SupabaseClient } from '@supabase/supabase-js';
import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from 'react';
import { apiClient } from '../api/client';
import type { MeResponse } from '../types/api';
import { isPublicSupabaseKey, isPublicSupabaseUrl } from './publicConfig';
import { clearAuthCallback, readAuthCallback } from './redirect';

const DEMO_TOKEN = 'verilens_access_token';
const RECOVERY_USER = 'verilens_recovery_user';
const RESET_NOTICE = 'If an account exists for this email, you’ll receive a password reset link.';
const LINK_ERROR = 'This email link is invalid or has expired. Request a new link and try again.';

let liveClient: SupabaseClient | undefined;

function getLiveClient() {
  const url = import.meta.env.VITE_SUPABASE_URL as string | undefined;
  const key = import.meta.env.VITE_SUPABASE_PUBLISHABLE_KEY as string | undefined;
  if (!url || !key || !isPublicSupabaseUrl(url) || !isPublicSupabaseKey(key)) return null;
  // Keep the SDK’s storage and implicit email callbacks compatible with the existing app.
  return liveClient ??= createClient(url, key, {
    auth: {
      detectSessionInUrl: (callbackUrl, params) =>
        /^\/login\/?$/.test(callbackUrl.pathname) &&
        Boolean(params.access_token || params.error || params.error_code || params.error_description),
    },
  });
}

interface Candidate {
  token: string;
  subject?: string;
}

interface Verified {
  token: string;
  profile: MeResponse;
}

interface AuthContextValue {
  token: string | null;
  user: MeResponse | null;
  loading: boolean;
  recovery: boolean;
  recoveryReady: boolean;
  authError: string | null;
  appMode: 'demo' | 'live';
  supabaseConfigured: boolean;
  loginDemo: (userId: string, displayName: string) => Promise<void>;
  loginWithSupabase: (email: string, password: string) => Promise<void>;
  registerWithSupabase: (email: string, password: string, name: string) => Promise<string>;
  resetPasswordWithSupabase: (email: string) => Promise<string>;
  updateRecoveredPassword: (password: string) => Promise<void>;
  logout: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const appMode = import.meta.env.VITE_APP_MODE === 'demo' ? 'demo' : 'live';
  const [callback] = useState(readAuthCallback);
  const pendingRecovery = useRef(callback.recovery && callback.hasResponse);
  const [supabase] = useState(() => appMode === 'live' ? getLiveClient() : null);
  const [initializing, setInitializing] = useState(Boolean(supabase));
  const [recovery, setRecovery] = useState(false);
  const [authError, setAuthError] = useState<string | null>(null);
  const [candidate, setCandidate] = useState<Candidate | null>(() => {
    const token = appMode === 'demo' ? sessionStorage.getItem(DEMO_TOKEN) : null;
    return token ? { token } : null;
  });
  const [verified, setVerified] = useState<Verified | null>(null);
  const signingOut = useRef(false);

  useEffect(() => {
    if (appMode === 'live') sessionStorage.removeItem(DEMO_TOKEN);
    if (!supabase) {
      if (callback.hasResponse || callback.recovery) {
        clearAuthCallback();
        setAuthError('Email links require a configured live authentication environment.');
      }
      return;
    }

    let active = true;
    const { data: { subscription } } = supabase.auth.onAuthStateChange((event, session) => {
      // Keep this callback synchronous. The SDK may still hold its auth lock.
      if (!active || (signingOut.current && event !== 'SIGNED_OUT')) return;
      if (event === 'PASSWORD_RECOVERY' && session) {
        pendingRecovery.current = false;
        localStorage.setItem(RECOVERY_USER, session.user.id);
        setAuthError(null);
      } else if (pendingRecovery.current && event !== 'SIGNED_OUT') {
        // INITIAL_SESSION can precede PASSWORD_RECOVERY on the same callback.
        return;
      }

      if (!session) {
        if (event === 'SIGNED_OUT') localStorage.removeItem(RECOVERY_USER);
        setRecovery(false);
        setVerified(null);
        setCandidate(null);
      } else {
        setRecovery(localStorage.getItem(RECOVERY_USER) === session.user.id);
        setCandidate((current) => current?.token === session.access_token
          ? current : { token: session.access_token, subject: session.user.id });
      }
      setInitializing(false);
    });

    function finishCallback(failed: boolean) {
      if (!active) return;
      if (callback.hasResponse || callback.recovery) clearAuthCallback();
      if (failed || (callback.recovery && !callback.hasResponse)) {
        pendingRecovery.current = false;
        setAuthError(callback.hasResponse || callback.recovery
          ? LINK_ERROR
          : 'We couldn’t restore your session. Please sign in again.');
        setInitializing(false);
      }
    }

    void supabase.auth.initialize().then(({ error }) => {
      finishCallback(Boolean(error));
    }).catch(() => finishCallback(true));
    return () => {
      active = false;
      subscription.unsubscribe();
    };
  }, [appMode, callback, supabase]);

  const subject = candidate?.subject;
  useEffect(() => {
    if (!subject) return;
    function syncRecovery(event: StorageEvent) {
      if (event.key === RECOVERY_USER) setRecovery(event.newValue === subject);
    }
    window.addEventListener('storage', syncRecovery);
    return () => window.removeEventListener('storage', syncRecovery);
  }, [subject]);

  useEffect(() => {
    if (!candidate) return;
    let active = true;
    const verify = async () => {
      try {
        const profile = await apiClient.getMe(candidate.token);
        if (!profile?.user_id || profile.mode !== appMode ||
            (candidate.subject && profile.user_id !== candidate.subject)) {
          throw new Error('Session profile mismatch');
        }
        if (active) setVerified({ token: candidate.token, profile });
      } catch {
        if (!active) return;
        sessionStorage.removeItem(DEMO_TOKEN);
        setCandidate(null);
        setVerified(null);
        setAuthError('We couldn’t verify your workspace session. Please sign in again.');
      }
    };
    void verify();
    return () => { active = false; };
  }, [appMode, candidate]);

  const currentProfile = candidate && verified?.token === candidate.token ? verified : null;
  // A same-account refresh can keep the previously verified workspace mounted while /me checks the new token.
  const priorProfile = subject && subject === verified?.profile.user_id ? verified : null;
  const workspace = recovery || initializing ? null : currentProfile ?? priorProfile;

  function liveAuth() {
    if (!supabase) throw new Error('Live authentication is unavailable in this environment.');
    return supabase.auth;
  }

  function acceptSignedInSession(session: Session) {
    localStorage.removeItem(RECOVERY_USER);
    setRecovery(false);
    setCandidate((current) => current?.token === session.access_token
      ? current : { token: session.access_token, subject: session.user.id });
  }

  async function loginDemo(userId: string, displayName: string) {
    if (appMode !== 'demo') throw new Error('Demo access is unavailable in this environment.');
    setAuthError(null);
    const { access_token } = await apiClient.demoLogin(userId, displayName);
    sessionStorage.setItem(DEMO_TOKEN, access_token);
    setCandidate({ token: access_token });
  }

  async function loginWithSupabase(email: string, password: string) {
    setAuthError(null);
    const { data, error } = await liveAuth().signInWithPassword({ email, password });
    if (error?.code === 'email_not_confirmed') throw new Error('Confirm your email before signing in.');
    if (error || !data.session) throw new Error('Sign-in failed. Check your email and password and try again.');
    acceptSignedInSession(data.session);
  }

  async function registerWithSupabase(email: string, password: string, name: string) {
    setAuthError(null);
    const { data, error } = await liveAuth().signUp({
      email,
      password,
      options: {
        emailRedirectTo: `${window.location.origin}/login`,
        ...(name ? { data: { full_name: name } } : {}),
      },
    });
    if (error?.code === 'weak_password') throw new Error('Choose a stronger password and try again.');
    if (error) throw new Error('We couldn’t create your account. Please try again.');
    if (!data.session) return 'Check your inbox for an email to confirm your account.';
    acceptSignedInSession(data.session);
    return 'Verifying your workspace session…';
  }

  async function resetPasswordWithSupabase(email: string) {
    setAuthError(null);
    const { error } = await liveAuth().resetPasswordForEmail(email, {
      redirectTo: `${window.location.origin}/login?intent=recovery`,
    });
    if (error && error.code !== 'user_not_found') {
      throw new Error('We couldn’t request a reset link. Please try again.');
    }
    return RESET_NOTICE;
  }

  async function updateRecoveredPassword(password: string) {
    if (!recovery || !currentProfile) throw new Error('Open a valid password reset link to continue.');
    const auth = liveAuth();
    const { data, error: sessionError } = await auth.getSession();
    if (sessionError || data.session?.access_token !== currentProfile.token ||
        data.session.user.id !== localStorage.getItem(RECOVERY_USER)) {
      throw new Error('Your recovery session changed. Open the reset link again to continue.');
    }
    const { error } = await auth.updateUser({ password });
    if (error?.code === 'same_password') throw new Error('Choose a password different from your current password.');
    if (error?.code === 'weak_password') throw new Error('Choose a stronger password and try again.');
    if (error) throw new Error('We couldn’t update your password. Try again or request a new reset link.');
    localStorage.removeItem(RECOVERY_USER);
    setAuthError(null);
    setRecovery(false);
  }

  async function logout() {
    if (signingOut.current) return;
    signingOut.current = true;
    setAuthError(null);
    try {
      const result = await supabase?.auth.signOut();
      if (result?.error) throw result.error;
      sessionStorage.removeItem(DEMO_TOKEN);
      if (supabase) localStorage.removeItem(RECOVERY_USER);
      setRecovery(false);
      setCandidate(null);
      setVerified(null);
    } catch {
      setAuthError('Sign-out failed. Please try again.');
    } finally {
      signingOut.current = false;
    }
  }

  return (
    <AuthContext.Provider value={{
      token: workspace?.token ?? null,
      user: workspace?.profile ?? null,
      loading: initializing || Boolean(candidate && !currentProfile && !workspace),
      recovery,
      recoveryReady: recovery && Boolean(currentProfile),
      authError,
      appMode,
      supabaseConfigured: Boolean(supabase),
      loginDemo,
      loginWithSupabase,
      registerWithSupabase,
      resetPasswordWithSupabase,
      updateRecoveredPassword,
      logout,
    }}>
      {children}
    </AuthContext.Provider>
  );
}

// eslint-disable-next-line react-refresh/only-export-components
export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used inside AuthProvider.');
  return ctx;
}

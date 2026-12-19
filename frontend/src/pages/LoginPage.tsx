import { useState, type FormEvent } from 'react';
import { Navigate, useLocation, useNavigate } from 'react-router-dom';
import { useAuth } from '../auth/AuthContext';

export function LoginPage() {
  const {
    user,
    appMode,
    supabaseConfigured,
    loginDemo,
    loginWithSupabase,
    registerWithSupabase,
    resetPasswordWithSupabase,
  } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const from = (location.state as { from?: string } | null)?.from || '/dashboard';

  const [authTab, setAuthTab] = useState<'signin' | 'register' | 'reset'>('signin');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [demoUserId, setDemoUserId] = useState('demo-analyst-1');
  const [demoName, setDemoName] = useState('Demo Analyst');
  const [error, setError] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  if (user) {
    return <Navigate to={from} replace />;
  }

  async function handleDemoSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await loginDemo(demoUserId.trim(), demoName.trim());
      navigate(from, { replace: true });
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Demo login failed.');
    } finally {
      setSubmitting(false);
    }
  }

  async function handleSupabaseSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setInfo(null);
    setSubmitting(true);
    try {
      if (authTab === 'signin') {
        await loginWithSupabase(email.trim(), password);
        navigate(from, { replace: true });
      } else if (authTab === 'register') {
        const msg = await registerWithSupabase(email.trim(), password);
        setInfo(msg);
      } else {
        const msg = await resetPasswordWithSupabase(email.trim());
        setInfo(msg);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Authentication failed.');
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="mx-auto max-w-md rounded-xl border border-slate-200 bg-white p-6 shadow-sm space-y-5">
      <div>
        <h1 className="text-xl font-bold text-navy-900">Sign in to VeriLens AI</h1>
        <p className="text-sm text-slate-600 mt-1">
          Access your private investigation workspace.
        </p>
      </div>

      {error && (
        <div role="alert" className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-800">
          {error}
        </div>
      )}
      {info && (
        <div role="status" className="rounded-lg border border-teal-200 bg-teal-50 p-3 text-sm text-teal-800">
          {info}
        </div>
      )}

      {appMode === 'demo' && (
        <form onSubmit={(e) => void handleDemoSubmit(e)} className="space-y-4 border-b border-slate-200 pb-5">
          <p className="text-xs font-semibold uppercase tracking-wide text-amber-800">
            Explicit Demo Access (Development / Isolation Only)
          </p>
          <div>
            <label htmlFor="demo-user-id" className="block text-sm font-medium text-slate-700">
              Demo User ID
            </label>
            <input
              id="demo-user-id"
              type="text"
              required
              minLength={3}
              value={demoUserId}
              onChange={(e) => setDemoUserId(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label htmlFor="demo-name" className="block text-sm font-medium text-slate-700">
              Display Name
            </label>
            <input
              id="demo-name"
              type="text"
              required
              value={demoName}
              onChange={(e) => setDemoName(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
            />
          </div>
          <button
            type="submit"
            disabled={submitting}
            className="w-full rounded-lg bg-navy-800 px-4 py-2 text-sm font-medium text-white hover:bg-navy-900 disabled:opacity-50"
          >
            {submitting ? 'Signing in...' : 'Sign in (Demo Mode)'}
          </button>
        </form>
      )}

      {supabaseConfigured ? (
        <div className="space-y-4">
          <div className="flex gap-2 border-b border-slate-200 text-xs font-medium">
            {(['signin', 'register', 'reset'] as const).map((tab) => (
              <button
                key={tab}
                type="button"
                onClick={() => setAuthTab(tab)}
                className={`px-3 py-2 border-b-2 ${
                  authTab === tab
                    ? 'border-teal-600 text-teal-700'
                    : 'border-transparent text-slate-500 hover:text-slate-700'
                }`}
              >
                {tab === 'signin' ? 'Sign In' : tab === 'register' ? 'Register' : 'Reset Password'}
              </button>
            ))}
          </div>

          <form onSubmit={(e) => void handleSupabaseSubmit(e)} className="space-y-3">
            <div>
              <label htmlFor="auth-email" className="block text-sm font-medium text-slate-700">
                Email
              </label>
              <input
                id="auth-email"
                type="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
            {authTab !== 'reset' && (
              <div>
                <label htmlFor="auth-password" className="block text-sm font-medium text-slate-700">
                  Password
                </label>
                <input
                  id="auth-password"
                  type="password"
                  required
                  minLength={6}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
            )}
            <button
              type="submit"
              disabled={submitting}
              className="w-full rounded-lg bg-teal-600 px-4 py-2 text-sm font-medium text-white hover:bg-teal-700 disabled:opacity-50"
            >
              {submitting
                ? 'Submitting...'
                : authTab === 'signin'
                  ? 'Sign in with Email'
                  : authTab === 'register'
                    ? 'Create Account'
                    : 'Send Reset Link'}
            </button>
          </form>
        </div>
      ) : (
        appMode === 'live' && (
          <p className="text-sm text-rose-700">
            Supabase client configuration (`VITE_SUPABASE_URL`, `VITE_SUPABASE_PUBLISHABLE_KEY`) is missing.
          </p>
        )
      )}
    </div>
  );
}

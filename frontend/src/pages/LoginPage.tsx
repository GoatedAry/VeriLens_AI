import { useId, type CSSProperties } from 'react';
import { ArrowLeft } from 'lucide-react';
import { Link, Navigate, useLocation } from 'react-router-dom';
import { useAuth } from '../auth/AuthContext';
import { postLoginDestination } from '../auth/redirect';
import { VesperGlassAuth, type AuthRequest } from '../auth/VesperGlassAuth';
import { LoadingState } from '../components/ui/LoadingState';
import { Panel } from '../components/ui/Surface';
import ribbons from '../auth/ribbons.webp';
import '../auth/vesper.css';

export function LoginPage() {
  const auth = useAuth();
  const location = useLocation();
  const gradeId = 'verilens-grade-' + useId().replace(/[^a-zA-Z0-9_-]/g, '');
  const sceneStyle = {
    '--vesper-grade': `url(#${gradeId})`,
    '--vesper-art': `url("${ribbons}")`,
  } as CSSProperties;
  const demo = auth.appMode === 'demo';
  const mode = demo ? 'demo' : auth.recoveryReady ? 'recover' : 'signin';

  if (auth.user && !auth.authError) {
    return <Navigate to={postLoginDestination(location.state)} replace />;
  }

  async function submit(request: AuthRequest): Promise<void | string> {
    switch (request.mode) {
      case 'demo':
        try {
          return await auth.loginDemo(request.userId, request.displayName);
        } catch {
          throw new Error('Demo access is unavailable. Check that the API is running in demo mode.');
        }
      case 'signin': return auth.loginWithSupabase(request.email, request.password);
      case 'signup': return auth.registerWithSupabase(request.email, request.password, request.name);
      case 'reset': return auth.resetPasswordWithSupabase(request.email);
      case 'recover': return auth.updateRecoveredPassword(request.password);
    }
  }

  return (
    <main className="vesper-scene" data-verilens-route="auth" style={sceneStyle}>
      <svg className="vesper-grade" width="0" height="0" aria-hidden="true" focusable="false">
        <defs>
          <filter id={gradeId} colorInterpolationFilters="sRGB">
            <feColorMatrix type="matrix" values=".26 .50 .17 0 0   .29 .53 .20 0 0   .36 .56 .25 0 0   0 0 0 1 0" />
          </filter>
        </defs>
      </svg>
      <div className="vesper-atmosphere" aria-hidden="true" />
      <div className="auth-layout">
        <div className="auth-context">
          <Link className="auth-back" to="/"><ArrowLeft size={15} aria-hidden="true" /> Back to overview</Link>
          {demo && <p className="auth-demo">DEMO — fixture data</p>}
        </div>
        {demo || auth.supabaseConfigured ? (
          <VesperGlassAuth
            key={mode}
            initialMode={mode}
            checking={auth.loading}
            error={auth.authError}
            onSubmit={submit}
            onCancelRecovery={auth.logout}
          />
        ) : (
          <Panel glass className="auth-fallback">
            <h1>Sign in to VeriLens AI</h1>
            {auth.loading ? <LoadingState label="Checking session…" /> :
              <p role="alert">{auth.authError ?? 'Live authentication is not configured for this environment.'}</p>}
          </Panel>
        )}
      </div>
    </main>
  );
}

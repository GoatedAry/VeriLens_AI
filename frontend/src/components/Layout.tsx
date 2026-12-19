import { ShieldCheck } from 'lucide-react';
import { Link, NavLink, Outlet } from 'react-router-dom';
import { useAuth } from '../auth/AuthContext';

export function Layout() {
  const { user, appMode, logout } = useAuth();

  return (
    <div className="min-h-screen flex flex-col bg-slate-50 text-slate-900 overflow-x-hidden">
      {appMode === 'demo' && (
        <div
          role="status"
          className="bg-amber-100 border-b border-amber-300 text-amber-950 px-4 py-1.5 text-center text-xs font-semibold tracking-wide"
        >
          DEMO — fixture data mode active. Results use controlled demonstration fixtures, not live web claims.
        </div>
      )}

      <header className="bg-navy-900 text-white border-b border-navy-700">
        <div className="mx-auto max-w-6xl px-4 py-3 flex flex-wrap items-center justify-between gap-3">
          <Link to="/" className="flex items-center gap-2 font-semibold text-base tracking-tight">
            <ShieldCheck className="h-5 w-5 text-teal-400" aria-hidden="true" />
            <span>VeriLens AI</span>
          </Link>

          <nav aria-label="Primary navigation" className="flex flex-wrap items-center gap-4 text-sm">
            {user ? (
              <>
                <NavLink
                  to="/dashboard"
                  className={({ isActive }) =>
                    isActive ? 'text-teal-300 font-medium' : 'text-slate-200 hover:text-white'
                  }
                >
                  Dashboard
                </NavLink>
                <NavLink
                  to="/investigations/new"
                  className={({ isActive }) =>
                    isActive ? 'text-teal-300 font-medium' : 'text-slate-200 hover:text-white'
                  }
                >
                  New Investigation
                </NavLink>
                <NavLink
                  to="/settings"
                  className={({ isActive }) =>
                    isActive ? 'text-teal-300 font-medium' : 'text-slate-200 hover:text-white'
                  }
                >
                  Settings
                </NavLink>
                <button
                  type="button"
                  onClick={() => void logout()}
                  className="rounded border border-slate-600 px-2.5 py-1 text-xs text-slate-200 hover:bg-navy-800"
                >
                  Sign out
                </button>
              </>
            ) : (
              <NavLink
                to="/login"
                className="rounded bg-teal-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-teal-700"
              >
                Sign in
              </NavLink>
            )}
          </nav>
        </div>
      </header>

      <main className="flex-1 mx-auto w-full max-w-6xl px-4 py-6">
        <Outlet />
      </main>

      <footer className="border-t border-slate-200 bg-white py-4 px-4 text-xs text-slate-500">
        <div className="mx-auto max-w-6xl flex flex-wrap items-center justify-between gap-2">
          <span>VeriLens AI — Evidence-linked investigation workspace</span>
          <span>Outputs reflect retrieved evidence and explicit limitations, never absolute truth.</span>
        </div>
      </footer>
    </div>
  );
}

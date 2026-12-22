import { History, LogOut, Plus, Settings } from 'lucide-react';
import { Suspense, useEffect, useRef } from 'react';
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom';
import { useAuth } from '../auth/AuthContext';
import { Button } from './ui/Button';
import { LoadingState } from './ui/LoadingState';
import '../styles/workspace.css';

const destinations = [
  { to: '/dashboard', label: 'Dashboard', icon: History },
  { to: '/investigations/new', label: 'New Investigation', icon: Plus },
  { to: '/settings', label: 'Settings', icon: Settings },
];

export function Layout() {
  const { user, appMode, logout, authError } = useAuth();
  const { pathname } = useLocation();
  const main = useRef<HTMLElement>(null);
  const previousPath = useRef(pathname);

  useEffect(() => {
    if (previousPath.current === pathname) return;
    previousPath.current = pathname;
    main.current?.focus();
  }, [pathname]);

  return (
    <div data-verilens-route="workspace" className="workspace">
      <a className="ws-skip" href="#workspace-content" onClick={(event) => {
        event.preventDefault();
        main.current?.focus();
      }}>Skip to content</a>
      {appMode === 'demo' && (
        <div role="status" className="ws-demo">
          DEMO — fixture data mode active. Results use controlled demonstration fixtures, not live web claims.
        </div>
      )}
      <header className="ws-header">
        <div className="ws-width ws-bar">
          <Link to="/" className="ws-brand">
            <img src="/favicon.svg" alt="" width="27" height="27" />
            <span>VeriLens <span>AI</span></span>
          </Link>
          {user && (
            <>
              <nav aria-label="Primary navigation" className="ws-nav">
                {destinations.map(({ to, label, icon: Icon }) => (
                  <NavLink key={to} to={to} end>
                    <Icon size={16} aria-hidden="true" />{label}
                  </NavLink>
                ))}
              </nav>
              <div className="ws-account">
                <span className="ws-account-name" title={user.display_name}>{user.display_name}</span>
                <Button variant="secondary" className="ws-signout" onClick={() => void logout()}>
                  <LogOut size={16} aria-hidden="true" />Sign out
                </Button>
              </div>
            </>
          )}
        </div>
      </header>
      <main ref={main} id="workspace-content" tabIndex={-1} className="ws-width ws-main">
        {user && authError && <p role="alert" className="ws-alert">{authError}</p>}
        <div className="ws-page">
          <Suspense fallback={<LoadingState label="Loading page…" />}>
            <Outlet />
          </Suspense>
        </div>
      </main>
      <footer className="ws-footer">
        <div className="ws-width">
          <span>VeriLens AI</span>
          <span>Findings reflect retrieved evidence and its limitations.</span>
        </div>
      </footer>
    </div>
  );
}

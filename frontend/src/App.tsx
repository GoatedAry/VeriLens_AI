import { lazy, Suspense } from 'react';
import { BrowserRouter, Navigate, Outlet, Route, Routes, useLocation } from 'react-router-dom';
import { AuthProvider, useAuth } from './auth/AuthContext';
import { Layout } from './components/Layout';
import { LoadingState } from './components/ui/LoadingState';

const LandingPage = lazy(() => import('./pages/LandingPage').then(({ LandingPage }) => ({ default: LandingPage })));
const LoginPage = lazy(() => import('./pages/LoginPage').then(({ LoginPage }) => ({ default: LoginPage })));
const DashboardPage = lazy(() => import('./pages/DashboardPage').then(({ DashboardPage }) => ({ default: DashboardPage })));
const NewInvestigationPage = lazy(() => import('./pages/NewInvestigationPage').then(({ NewInvestigationPage }) => ({ default: NewInvestigationPage })));
const InvestigationDetailPage = lazy(() => import('./pages/InvestigationDetailPage').then(({ InvestigationDetailPage }) => ({ default: InvestigationDetailPage })));
const SettingsPage = lazy(() => import('./pages/SettingsPage').then(({ SettingsPage }) => ({ default: SettingsPage })));

function RequireAuth() {
  const { user, loading } = useAuth();
  const location = useLocation();

  if (loading) {
    return <LoadingState label="Checking session…" />;
  }
  if (!user) {
    const from = location.pathname + location.search + location.hash;
    return <Navigate to="/login" state={{ from }} replace />;
  }
  return <Outlet />;
}

export function AppRoutes() {
  return (
    <Routes>
      <Route
        path="/"
        element={
          <Suspense
            fallback={
              <div data-verilens-route="landing" className="min-h-screen bg-[var(--vl-obsidian)] p-4">
                <LoadingState label="Loading page…" />
              </div>
            }
          >
            <LandingPage />
          </Suspense>
        }
      />
      <Route path="/login" element={
        <Suspense fallback={
          <div data-verilens-route="auth" className="min-h-screen bg-[var(--vl-obsidian)] p-4">
            <LoadingState label="Loading sign-in…" />
          </div>
        }>
          <LoginPage />
        </Suspense>
      } />
      <Route element={<Layout />}>
        <Route element={<RequireAuth />}>
          <Route path="/dashboard" element={<DashboardPage />} />
          <Route path="/investigations/new" element={<NewInvestigationPage />} />
          <Route path="/investigations/:id" element={<InvestigationDetailPage />} />
          <Route path="/settings" element={<SettingsPage />} />
        </Route>
      </Route>
    </Routes>
  );
}

export default function App() {
  return (
    <BrowserRouter>
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </BrowserRouter>
  );
}

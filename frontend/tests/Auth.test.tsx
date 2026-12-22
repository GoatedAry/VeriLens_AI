import type { AuthChangeEvent, Session } from '@supabase/supabase-js';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, useLocation } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { apiClient } from '../src/api/client';
import { AppRoutes } from '../src/App';
import { AuthProvider, useAuth } from '../src/auth/AuthContext';
import { isPublicSupabaseKey, isPublicSupabaseUrl } from '../src/auth/publicConfig';
import { postLoginDestination } from '../src/auth/redirect';
import type { MeResponse } from '../src/types/api';

const sdk = vi.hoisted(() => ({
  initialize: vi.fn(),
  onAuthStateChange: vi.fn(),
  signInWithPassword: vi.fn(),
  signUp: vi.fn(),
  resetPasswordForEmail: vi.fn(),
  getSession: vi.fn(),
  updateUser: vi.fn(),
  signOut: vi.fn(),
}));
vi.mock('@supabase/supabase-js', () => ({ createClient: () => ({ auth: sdk }) }));

const profile: MeResponse = {
  user_id: 'live-user',
  display_name: 'Verifier',
  role: 'user',
  mode: 'live',
  capabilities: {
    ocr_enabled: true,
    image_classifier_enabled: false,
    live_search_configured: true,
    fact_check_configured: false,
    llm_configured: true,
  },
};

type AuthListener = (event: AuthChangeEvent, session: Session | null) => void;
const subscribers = new Set<AuthListener>();

function session(token: string, id = profile.user_id): Session {
  return {
    access_token: token,
    refresh_token: 'mock-refresh',
    expires_in: 3600,
    token_type: 'bearer',
    user: { id, app_metadata: {}, user_metadata: {}, aud: 'authenticated', created_at: '' },
  };
}

function emit(event: AuthChangeEvent, value: Session | null) {
  for (const listener of subscribers) listener(event, value);
}

function Probe() {
  const { token } = useAuth();
  const location = useLocation();
  return <output aria-label="Test route and token">{location.pathname + location.search + location.hash}|{token ?? ''}</output>;
}

async function showApp(path = '/login', state?: unknown) {
  if (window.location.pathname === '/') window.history.replaceState({}, '', '/login');
  await act(async () => {
    render(
      <MemoryRouter initialEntries={[{ pathname: path.split(/[?#]/, 1)[0],
        search: path.includes('?') ? '?' + path.split('?')[1].split('#')[0] : '',
        hash: path.includes('#') ? '#' + path.split('#')[1] : '', state }]}>
        <AuthProvider>
          <AppRoutes />
          <Probe />
        </AuthProvider>
      </MemoryRouter>,
    );
  });
}

function routeAndToken() {
  return screen.getByLabelText('Test route and token').textContent;
}

function fill(label: string, value: string) {
  fireEvent.change(screen.getByLabelText(label, { exact: true, selector: 'input' }), { target: { value } });
}

describe('Vesper authentication with a mocked Supabase SDK and API', () => {
  beforeEach(() => {
    vi.resetAllMocks();
    vi.stubEnv('VITE_APP_MODE', 'live');
    vi.stubEnv('VITE_SUPABASE_URL', 'https://verilens-test.supabase.co');
    vi.stubEnv('VITE_SUPABASE_PUBLISHABLE_KEY', 'sb_publishable_mock_key');
    vi.stubGlobal('matchMedia', () => ({ matches: true, addEventListener() {}, removeEventListener() {} }));
    sessionStorage.clear();
    localStorage.clear();
    window.history.replaceState({}, '', '/');
    subscribers.clear();

    sdk.initialize.mockResolvedValue({ error: null });
    sdk.onAuthStateChange.mockImplementation((listener: AuthListener) => {
      subscribers.add(listener);
      return { data: { subscription: { unsubscribe: () => subscribers.delete(listener) } } };
    });
    sdk.signOut.mockImplementation(async () => {
      emit('SIGNED_OUT', null);
      return { error: null };
    });
    vi.spyOn(apiClient, 'getMe').mockResolvedValue(profile);
    vi.spyOn(apiClient, 'listInvestigations').mockResolvedValue({ items: [], next_cursor: null });
    vi.spyOn(apiClient, 'demoLogin').mockResolvedValue({
      access_token: 'mock-demo', token_type: 'bearer', user: { ...profile, mode: 'demo' },
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllEnvs();
    vi.unstubAllGlobals();
  });

  it('preserves the protected destination and waits for backend verification after sign-in', async () => {
    await showApp('/investigations/new?source=entry#text');
    await act(async () => emit('INITIAL_SESSION', null));
    await screen.findByRole('heading', { name: 'Welcome back' });
    expect(routeAndToken()).toBe('/login|');
    expect(screen.queryByText('Remember me')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /google|apple|demo/i })).not.toBeInTheDocument();

    const signIn = () => fireEvent.click(screen.getByRole('button', { name: 'Sign in' }));
    fill('Email address', 'reader@example.com');
    fill('Password', 'mock-password');
    fireEvent.click(screen.getByRole('button', { name: 'Show password' }));
    expect(screen.getByLabelText('Password', { exact: true })).toHaveAttribute('type', 'text');

    sdk.signInWithPassword.mockResolvedValueOnce({ data: { session: null }, error: { code: 'invalid_credentials' } });
    signIn();
    expect(await screen.findByRole('alert')).toHaveTextContent(/sign-in failed/i);
    expect(apiClient.getMe).not.toHaveBeenCalled();

    let approve!: (value: MeResponse) => void;
    vi.mocked(apiClient.getMe).mockReturnValueOnce(new Promise(resolve => { approve = resolve; }));
    sdk.signInWithPassword.mockResolvedValueOnce({ data: { session: session('signed-in') }, error: null });
    signIn();
    await waitFor(() => expect(apiClient.getMe).toHaveBeenCalledWith('signed-in'));
    expect(routeAndToken()).toBe('/login|');
    await act(async () => approve(profile));
    await screen.findByRole('heading', { name: 'New Investigation' });
    expect(routeAndToken()).toBe('/investigations/new?source=entry#text|signed-in');
  });

  it('keeps an unconfirmed registration on login and uses a fixed confirmation URL', async () => {
    sdk.signUp.mockResolvedValue({ data: { session: null }, error: null });
    await showApp();
    await act(async () => emit('INITIAL_SESSION', null));
    fireEvent.click(await screen.findByRole('button', { name: 'Sign up' }));
    fill('Full name (optional)', 'A Verifier');
    fill('Email address', 'reader@example.com');
    fill('Password', 'mock-password');
    fill('Confirm password', 'mock-password');
    fireEvent.click(screen.getByRole('button', { name: 'Create account' }));

    expect(await screen.findByText(/check your inbox/i)).toBeInTheDocument();
    expect(sdk.signUp).toHaveBeenCalledWith({
      email: 'reader@example.com',
      password: 'mock-password',
      options: { emailRedirectTo: window.location.origin + '/login', data: { full_name: 'A Verifier' } },
    });
    expect(apiClient.getMe).not.toHaveBeenCalled();
    expect(routeAndToken()).toBe('/login|');
  });

  it('accepts the email confirmation session only after /me and removes callback credentials', async () => {
    window.history.replaceState({}, '', '/login#access_token=mock-confirmed&refresh_token=mock-refresh&type=signup');
    await showApp('/login', { from: '//untrusted.example/dashboard' });
    await act(async () => emit('SIGNED_IN', session('confirmed')));
    await screen.findByRole('heading', { name: 'Your Investigations' });
    expect(apiClient.getMe).toHaveBeenCalledWith('confirmed');
    expect(routeAndToken()).toBe('/dashboard|confirmed');
    expect(window.location.hash).toBe('');
  });

  it('requests a reset link without revealing account existence', async () => {
    sdk.resetPasswordForEmail.mockResolvedValue({ error: { code: 'user_not_found' } });
    await showApp();
    await act(async () => emit('INITIAL_SESSION', null));
    fireEvent.click(await screen.findByRole('button', { name: 'Forgot password?' }));
    fill('Email address', 'reader@example.com');
    fireEvent.click(screen.getByRole('button', { name: 'Send reset link' }));
    expect(await screen.findByText(/if an account exists/i)).toBeInTheDocument();
    expect(sdk.resetPasswordForEmail).toHaveBeenCalledWith('reader@example.com', {
      redirectTo: window.location.origin + '/login?intent=recovery',
    });
  });

  it('quarantines the recovery session until password update and checks confirmation', async () => {
    window.history.replaceState({}, '', '/login?intent=recovery#access_token=mock-recovered&type=recovery');
    sdk.updateUser.mockResolvedValue({ error: null });
    sdk.getSession.mockResolvedValue({ data: { session: session('different-account', 'someone-else') }, error: null });
    await showApp();
    await act(async () => emit('INITIAL_SESSION', session('recovered')));
    expect(routeAndToken()).toBe('/login|');
    expect(apiClient.getMe).not.toHaveBeenCalled();
    await act(async () => emit('PASSWORD_RECOVERY', session('recovered')));
    await screen.findByRole('heading', { name: 'New password' });
    expect(apiClient.getMe).toHaveBeenCalledWith('recovered');
    expect(routeAndToken()).toBe('/login|');
    fill('New password', 'mock-new-password');
    fill('Confirm password', 'different-password');
    const submit = () => fireEvent.submit(screen.getByRole('form', { name: 'Update password' }));
    submit();
    expect(await screen.findByRole('alert')).toHaveTextContent('Enter the same password in both fields.');
    expect(sdk.updateUser).not.toHaveBeenCalled();
    fill('Confirm password', 'mock-new-password');
    submit();
    expect(await screen.findByRole('alert')).toHaveTextContent(/recovery session changed/i);
    expect(sdk.updateUser).not.toHaveBeenCalled();
    sdk.getSession.mockResolvedValueOnce({ data: { session: session('recovered') }, error: null });
    submit();
    await screen.findByRole('heading', { name: 'Your Investigations' });
    expect(sdk.updateUser).toHaveBeenCalledWith({ password: 'mock-new-password' });
    expect(routeAndToken()).toBe('/dashboard|recovered');
  });

  it('reports an expired recovery callback without opening an update form', async () => {
    window.history.replaceState({}, '', '/login?intent=recovery#error_code=otp_expired&error_description=untrusted');
    sdk.initialize.mockResolvedValue({ error: { code: 'otp_expired' } });
    await showApp();
    await act(async () => emit('INITIAL_SESSION', null));
    expect(await screen.findByRole('alert')).toHaveTextContent(/invalid or has expired/i);
    expect(screen.queryByLabelText('New password')).not.toBeInTheDocument();
    expect(window.location.href).not.toMatch(/untrusted|otp_expired|intent/);
  });

  it('restores a recovery session after reload without granting workspace access', async () => {
    localStorage.setItem('verilens_recovery_user', profile.user_id);
    await showApp('/settings');
    await act(async () => emit('INITIAL_SESSION', session('recovery-restored')));
    expect(await screen.findByRole('heading', { name: 'New password' })).toBeInTheDocument();
    expect(routeAndToken()).toBe('/login|');
    expect(screen.queryByRole('heading', { name: 'Account & Privacy Settings' })).not.toBeInTheDocument();
  });

  it('restores a session, verifies refreshed tokens, and signs out through Supabase', async () => {
    await showApp('/settings');
    await act(async () => emit('INITIAL_SESSION', session('stored')));
    await screen.findByRole('heading', { name: 'Account & Privacy Settings' });
    expect(routeAndToken()).toBe('/settings|stored');
    await act(async () => emit('TOKEN_REFRESHED', session('refreshed')));
    await waitFor(() => expect(routeAndToken()).toBe('/settings|refreshed'));
    expect(apiClient.getMe).toHaveBeenCalledWith('refreshed');

    sdk.signOut.mockResolvedValueOnce({ error: {} });
    fireEvent.click(screen.getAllByRole('button', { name: 'Sign out' })[0]);
    expect(await screen.findByRole('alert')).toHaveTextContent(/sign-out failed/i);
    expect(routeAndToken()).toBe('/settings|refreshed');
    fireEvent.click(screen.getAllByRole('button', { name: 'Sign out' })[0]);
    await screen.findByRole('heading', { name: 'Welcome back' });
    expect(routeAndToken()).toBe('/login|');
  });

  it('denies workspace access when /me rejects a restored session', async () => {
    vi.mocked(apiClient.getMe).mockRejectedValueOnce(new Error('denied'));
    await showApp('/settings');
    await act(async () => emit('INITIAL_SESSION', session('unverified')));
    expect(await screen.findByRole('alert')).toHaveTextContent(/couldn’t verify/i);
    expect(routeAndToken()).toBe('/login|');
  });

  it('ignores cached demo tokens when browser mode is missing and enables demo only explicitly', async () => {
    vi.stubEnv('VITE_APP_MODE', '');
    vi.stubEnv('VITE_SUPABASE_URL', '');
    sessionStorage.setItem('verilens_access_token', 'mock-demo');
    await showApp();
    expect(await screen.findByRole('alert')).toHaveTextContent(/live authentication is not configured/i);
    expect(screen.queryByRole('button', { name: /demo/i })).not.toBeInTheDocument();
    expect(sessionStorage.getItem('verilens_access_token')).toBeNull();
    expect(apiClient.demoLogin).not.toHaveBeenCalled();
  });

  it('uses the existing demo login endpoint and still verifies /me in demo mode', async () => {
    vi.stubEnv('VITE_APP_MODE', 'demo');
    vi.mocked(apiClient.getMe).mockResolvedValue({ ...profile, mode: 'demo' });
    await showApp();
    fireEvent.click(await screen.findByRole('button', { name: 'Sign in (Demo Mode)' }));
    await screen.findByRole('heading', { name: 'Your Investigations' });
    expect(apiClient.demoLogin).toHaveBeenCalledWith('demo-analyst-1', 'Demo Analyst');
    expect(apiClient.getMe).toHaveBeenCalledWith('mock-demo');
    expect(sdk.onAuthStateChange).not.toHaveBeenCalled();
  });
});

describe('public auth configuration and redirects', () => {
  it.each(['https://outside.example/dashboard', '//outside.example', '/\\outside.example', '/login', '/%2Foutside.example'])(
    'rejects a disallowed destination %s',
    (from) => expect(postLoginDestination({ from })).toBe('/dashboard'),
  );

  it('keeps the query and fragment on an allowed deep link', () => {
    const from = '/investigations/test-123?tab=evidence#source';
    expect(postLoginDestination({ from })).toBe(from);
  });

  it('rejects server keys and credential-bearing URLs', () => {
    expect(isPublicSupabaseKey('sb_secret_fake')).toBe(false);
    expect(isPublicSupabaseKey('header.' + btoa('{"role":"service_role"}') + '.signature')).toBe(false);
    expect(isPublicSupabaseKey('header.' + btoa('{"role":"anon"}') + '.signature')).toBe(true);
    expect(isPublicSupabaseKey('sb_publishable_fake')).toBe(true);
    expect(isPublicSupabaseUrl('https://user:example@auth.example')).toBe(false);
    expect(isPublicSupabaseUrl('https://auth.example')).toBe(true);
  });
});

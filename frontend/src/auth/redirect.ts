const workspacePath = /^\/(?:dashboard|settings|investigations\/[a-zA-Z0-9_-]+)\/?$/;

export function postLoginDestination(state: unknown): string {
  const from = state && typeof state === 'object' && 'from' in state ? state.from : null;
  if (typeof from !== 'string' || from.includes('\\') ||
      !workspacePath.test(from.split(/[?#]/, 1)[0])) return '/dashboard';
  return from;
}

const callbackFields = [
  'access_token', 'refresh_token', 'expires_in', 'expires_at', 'token_type',
  'provider_token', 'provider_refresh_token', 'type', 'error', 'error_code', 'error_description',
];

export function readAuthCallback() {
  const url = new URL(window.location.href);
  const fragment = new URLSearchParams(url.hash.slice(1));
  const onLogin = url.pathname.replace(/\/$/, '') === '/login';
  const hasResponse = onLogin && [url.searchParams, fragment].some(
    (params) => ['access_token', 'error', 'error_code', 'error_description'].some((key) => params.has(key)),
  );
  const recovery = onLogin && (
    url.searchParams.get('intent') === 'recovery' ||
    fragment.get('type') === 'recovery' ||
    url.searchParams.get('type') === 'recovery'
  );
  return { hasResponse, recovery };
}

export function clearAuthCallback() {
  const url = new URL(window.location.href);
  if (url.pathname.replace(/\/$/, '') !== '/login') return;
  const fragment = new URLSearchParams(url.hash.slice(1));
  const hasAuthFragment = callbackFields.some((key) => fragment.has(key));
  callbackFields.forEach((key) => url.searchParams.delete(key));
  url.searchParams.delete('intent');
  if (hasAuthFragment) url.hash = '';
  window.history.replaceState(window.history.state, '', url);
}

export function isPublicSupabaseKey(key: string): boolean {
  if (key.startsWith('sb_publishable_') && key.length > 'sb_publishable_'.length) return true;

  // Legacy browser projects use an anon JWT. This is a configuration check, not token verification.
  const segments = key.split('.');
  if (segments.length !== 3) return false;
  try {
    const claims: unknown = JSON.parse(atob(segments[1].replace(/-/g, '+').replace(/_/g, '/')));
    return Boolean(claims && typeof claims === 'object' && 'role' in claims && claims.role === 'anon');
  } catch {
    return false;
  }
}

export function isPublicSupabaseUrl(value: string): boolean {
  try {
    const url = new URL(value);
    const loopback = ['localhost', '127.0.0.1', '[::1]'].includes(url.hostname);
    return !url.username && !url.password && !url.search && !url.hash &&
      (url.protocol === 'https:' || (url.protocol === 'http:' && loopback));
  } catch {
    return false;
  }
}

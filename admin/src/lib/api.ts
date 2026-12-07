export const API_BASE_URL = ((import.meta as any).env?.VITE_API_BASE_URL || '').replace(/\/+$/, '');

export const resolveAdminApiUrl = (url: string): string => {
  if (!API_BASE_URL || !url.startsWith('/api/')) return url;
  return `${API_BASE_URL}${url}`;
};

// The admin session lives in an HttpOnly, Secure, SameSite=Strict cookie that scripts cannot read, so an
// XSS bug cannot steal it. The only cookie JavaScript reads is the CSRF double-submit token below.
const CSRF_COOKIE = 'agro_admin_csrf';
const CSRF_HEADER = 'X-CSRF-Token';
const SAFE_METHODS = new Set(['GET', 'HEAD', 'OPTIONS']);

export const getCsrfToken = (): string => {
  const hit = document.cookie.split('; ').find((c) => c.startsWith(`${CSRF_COOKIE}=`));
  return hit ? decodeURIComponent(hit.slice(CSRF_COOKIE.length + 1)) : '';
};

export const adminFetch = async (url: string, options: RequestInit = {}): Promise<Response> => {
  const method = (options.method || 'GET').toUpperCase();
  const headers: Record<string, string> = {};
  if (!(typeof FormData !== 'undefined' && options.body instanceof FormData)) {
    headers['Content-Type'] = 'application/json';
  }
  if (!SAFE_METHODS.has(method)) {
    const csrf = getCsrfToken();
    if (csrf) headers[CSRF_HEADER] = csrf;
  }
  return fetch(resolveAdminApiUrl(url), {
    ...options,
    credentials: 'include',
    headers: { ...headers, ...((options.headers as Record<string, string>) || {}) },
  });
};

export const API = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';

export function token() {
  if (typeof window === 'undefined') return '';
  return localStorage.getItem('retailiq_token') || '';
}

/**
 * Perform an authenticated request and return both the parsed body and the
 * response headers. Paginated endpoints advertise their row count in
 * X-Total-Count, which api() alone would throw away.
 */
async function request(path: string, options: RequestInit = {}): Promise<{ data: any; headers: Headers }> {
  const headers = new Headers(options.headers);
  if (!headers.has('Content-Type') && options.body && !(options.body instanceof FormData)) {
    headers.set('Content-Type', 'application/json');
  }
  const t = token();
  if (t) headers.set('Authorization', `Bearer ${t}`);
  const r = await fetch(`${API}${path}`, { ...options, headers, cache: 'no-store' });
  if (r.status === 401 && typeof window !== 'undefined') {
    localStorage.removeItem('retailiq_token');
    localStorage.removeItem('retailiq_user');
    window.location.href = '/login';
  }
  if (!r.ok) {
    const errorText = await r.text();
    let errorDetail = errorText;
    try {
      const parsed = JSON.parse(errorText);
      errorDetail = parsed.detail || errorText;
    } catch {}
    throw new Error(errorDetail);
  }
  const contentType = r.headers.get('content-type');
  const data = contentType && contentType.includes('application/json') ? await r.json() : await r.text();
  return { data, headers: r.headers };
}

export async function api(path: string, options: RequestInit = {}) {
  return (await request(path, options)).data;
}

/**
 * Same request, but resolved as a page: `{ items, total }`.
 *
 * Falls back to the array's own length when the header is absent (older
 * backend, or a non-paginated endpoint), so a missing header degrades to
 * "this is everything I have" instead of an empty catalog.
 */
export async function apiPaged(path: string, options: RequestInit = {}) {
  const { data, headers } = await request(path, options);
  const items = Array.isArray(data) ? data : [];
  const header = headers.get('X-Total-Count');
  const parsed = header == null ? items.length : Number(header);
  const total = Number.isFinite(parsed) && parsed >= items.length ? parsed : items.length;
  return { items, total };
}

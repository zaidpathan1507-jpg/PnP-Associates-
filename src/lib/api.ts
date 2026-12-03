const API_BASE = '/api/v1';
export const apiPath = (path: string) => `${API_BASE}${path}`;

type ErrorDetail = { code?: string; message?: string; uploaded_at?: string | null; checks?: unknown };

export class ApiError extends Error {
  constructor(public status: number, message: string, public detail?: ErrorDetail) { super(message); }
}

export function responseError(status: number, detail: unknown, fallback = 'The service is temporarily unavailable.') {
  if (typeof detail === 'string') return new ApiError(status, detail);
  if (detail && typeof detail === 'object') {
    const info = detail as ErrorDetail;
    if (typeof info.message === 'string') return new ApiError(status, info.message, info);
  }
  return new ApiError(status, fallback);
}

export async function apiResponse(path: string, options?: RequestInit): Promise<Response> {
  const headers = new Headers(options?.headers);
  if (options?.body) headers.set('Content-Type', 'application/json');
  const response = await fetch(apiPath(path), { ...options, headers, credentials: 'same-origin', cache: 'no-store' });
  if (!response.ok) {
    if (response.status === 401 && path !== '/auth/login' && path !== '/auth/me') window.dispatchEvent(new Event('pp-session-ended'));
    const body = await response.json().catch(() => null);
    throw responseError(response.status, body?.detail);
  }
  return response;
}

export async function apiRequest<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await apiResponse(path, options);
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

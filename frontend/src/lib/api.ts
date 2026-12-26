import { supabase } from './supabase';
import type { ApiErrorDetail, ApiErrorEnvelope } from '../types/api';

const ACTIVE_WORKSPACE_KEY = 'stockmind_active_workspace_id';

export function getStoredWorkspaceId(): string | null {
  try {
    return window.localStorage.getItem(ACTIVE_WORKSPACE_KEY);
  } catch {
    return null;
  }
}

export function setStoredWorkspaceId(id: string | null): void {
  try {
    if (id) {
      window.localStorage.setItem(ACTIVE_WORKSPACE_KEY, id);
    } else {
      window.localStorage.removeItem(ACTIVE_WORKSPACE_KEY);
    }
  } catch {
    // Ignore storage quota / privacy mode failures
  }
}

export class ApiClientError extends Error {
  status: number;
  code: string;
  requestId?: string;
  details?: Record<string, unknown>;
  retryAfterSeconds?: number;

  constructor(params: {
    status: number;
    code: string;
    message: string;
    requestId?: string;
    details?: Record<string, unknown>;
    retryAfterSeconds?: number;
  }) {
    super(params.message);
    this.name = 'ApiClientError';
    this.status = params.status;
    this.code = params.code;
    this.requestId = params.requestId;
    this.details = params.details;
    this.retryAfterSeconds = params.retryAfterSeconds;
  }
}

let unauthorizedListener: ((code: string) => void) | null = null;

export function setUnauthorizedListener(listener: ((code: string) => void) | null): void {
  unauthorizedListener = listener;
}

async function buildAuthHeaders(skipAuth?: boolean): Promise<Record<string, string>> {
  const headers: Record<string, string> = {};
  if (!skipAuth && supabase) {
    const { data } = await supabase.auth.getSession();
    const token = data.session?.access_token;
    if (token) {
      headers['Authorization'] = `Bearer ${token}`;
    }
  }
  const workspaceId = getStoredWorkspaceId();
  if (workspaceId && !skipAuth) {
    headers['X-Workspace-Id'] = workspaceId;
  }
  return headers;
}

async function parseErrorResponse(res: Response): Promise<ApiClientError> {
  const headerReqId = res.headers.get('X-Request-Id') ?? undefined;
  const retryHeader = res.headers.get('Retry-After');
  const retryAfterSeconds = retryHeader && /^\d+$/.test(retryHeader) ? Number(retryHeader) : undefined;

  let code = `HTTP_${res.status}`;
  let message = res.statusText || 'Request failed';
  let requestId = headerReqId;
  let details: Record<string, unknown> | undefined;

  try {
    const text = await res.text();
    if (text) {
      const parsed = JSON.parse(text) as Partial<ApiErrorEnvelope> & { detail?: string | ApiErrorDetail };
      if (parsed.error && typeof parsed.error === 'object') {
        code = parsed.error.code || code;
        message = parsed.error.message || message;
        requestId = parsed.error.request_id || requestId;
        details = parsed.error.details;
      } else if (typeof parsed.detail === 'string') {
        message = parsed.detail;
      } else if (parsed.detail && typeof parsed.detail === 'object') {
        code = parsed.detail.code || code;
        message = parsed.detail.message || message;
        details = parsed.detail.details;
      }
    }
  } catch {
    // Non-JSON error body
  }

  return new ApiClientError({
    status: res.status,
    code,
    message,
    requestId,
    details,
    retryAfterSeconds,
  });
}

export interface ApiFetchOptions extends RequestInit {
  skipAuth?: boolean;
  workspaceIdOverride?: string;
}

export async function apiFetch<T>(path: string, options: ApiFetchOptions = {}): Promise<T> {
  const { skipAuth, workspaceIdOverride, headers: customHeaders, body, ...rest } = options;

  const baseHeaders = await buildAuthHeaders(skipAuth);
  if (workspaceIdOverride && !skipAuth) {
    baseHeaders['X-Workspace-Id'] = workspaceIdOverride;
  }

  const isFormData = typeof FormData !== 'undefined' && body instanceof FormData;
  if (!isFormData && body !== undefined && !('Content-Type' in (customHeaders ?? {}))) {
    baseHeaders['Content-Type'] = 'application/json';
  }

  const response = await fetch(path, {
    ...rest,
    body,
    headers: {
      ...baseHeaders,
      ...(customHeaders as Record<string, string> | undefined),
    },
  });

  if (!response.ok) {
    const err = await parseErrorResponse(response);
    if (err.status === 401 && !skipAuth && unauthorizedListener) {
      unauthorizedListener(err.code);
    }
    throw err;
  }

  if (response.status === 204) {
    return undefined as T;
  }

  const contentType = response.headers.get('Content-Type') ?? '';
  if (contentType.includes('application/json')) {
    return (await response.json()) as T;
  }
  return (await response.text()) as unknown as T;
}

function triggerBrowserDownload(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function parseContentDispositionFilename(header: string | null, fallback: string): string {
  if (!header) return fallback;
  const utf8Match = /filename\*=UTF-8''([^;\n]+)/i.exec(header);
  if (utf8Match?.[1]) {
    try {
      return decodeURIComponent(utf8Match[1]);
    } catch {
      return utf8Match[1];
    }
  }
  const basicMatch = /filename="?([^";\n]+)"?/i.exec(header);
  if (basicMatch?.[1]) return basicMatch[1];
  return fallback;
}

export async function apiDownload(
  path: string,
  fallbackFilename: string,
  options: ApiFetchOptions = {}
): Promise<void> {
  const { skipAuth, workspaceIdOverride, headers: customHeaders, body, ...rest } = options;
  const baseHeaders = await buildAuthHeaders(skipAuth);
  if (workspaceIdOverride && !skipAuth) {
    baseHeaders['X-Workspace-Id'] = workspaceIdOverride;
  }
  if (body !== undefined && !(body instanceof FormData)) {
    baseHeaders['Content-Type'] = 'application/json';
  }

  const response = await fetch(path, {
    ...rest,
    body,
    headers: {
      ...baseHeaders,
      ...(customHeaders as Record<string, string> | undefined),
    },
  });

  if (!response.ok) {
    const err = await parseErrorResponse(response);
    if (err.status === 401 && !skipAuth && unauthorizedListener) {
      unauthorizedListener(err.code);
    }
    throw err;
  }

  const contentType = response.headers.get('Content-Type') ?? '';
  if (contentType.includes('application/json')) {
    const payload = (await response.json()) as { download_url?: string };
    if (payload.download_url) {
      await apiDownload(payload.download_url, fallbackFilename, { skipAuth });
      return;
    }
  }

  const blob = await response.blob();
  const filename = parseContentDispositionFilename(
    response.headers.get('Content-Disposition'),
    fallbackFilename
  );
  triggerBrowserDownload(blob, filename);
}

export function buildQueryString(params: Record<string, string | number | boolean | null | undefined>): string {
  const sp = new URLSearchParams();
  for (const [key, val] of Object.entries(params)) {
    if (val !== undefined && val !== null && val !== '') {
      sp.set(key, String(val));
    }
  }
  const str = sp.toString();
  return str ? `?${str}` : '';
}

export function newIdempotencyKey(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID();
  }
  return `sm_${Date.now()}_${Math.random().toString(36).slice(2, 10)}`;
}

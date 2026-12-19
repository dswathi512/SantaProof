/**
 * Centralized typed API client for the SantaProof backend.
 *
 * - Base URL from `VITE_API_BASE_URL` (no trailing slash assumed).
 * - Attaches `Authorization: Bearer <access token>` when a token
 *   provider yields one — the backend JWT authorizer validates it.
 * - Parses JSON request/response bodies; backend error bodies are
 *   `{"error": "<snake_case_code>"}` mapped to `ApiError`.
 * - HTTP semantics: 400 bad request, 401 unauthenticated/unlinked,
 *   403 forbidden, 404 not found, 409 conflict, 5xx internal.
 */

import { getConfig } from '../config';

export type HttpMethod = 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';

export class ApiError extends Error {
  readonly status: number;
  /** Machine-readable backend error code (e.g. "unauthorized"). */
  readonly code: string;

  constructor(status: number, code: string, message?: string) {
    super(message ?? `API request failed (${status}: ${code})`);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
  }
}

export class ApiNotConfiguredError extends Error {
  constructor() {
    super('SantaProof API is not configured (VITE_API_BASE_URL missing)');
    this.name = 'ApiNotConfiguredError';
  }
}

export interface RequestOptions {
  method?: HttpMethod;
  body?: unknown;
  /** Access token; when omitted no Authorization header is sent. */
  token?: string | null;
  /** Injectable fetch for tests. */
  fetchImpl?: typeof fetch;
}

function errorCode(payload: unknown, status: number): string {
  if (
    payload &&
    typeof payload === 'object' &&
    'error' in payload &&
    typeof (payload as { error: unknown }).error === 'string'
  ) {
    return (payload as { error: string }).error;
  }
  return status >= 500 ? 'internal_error' : 'request_failed';
}

export async function apiRequest<T = unknown>(
  path: string,
  options: RequestOptions = {},
): Promise<T> {
  const { apiBaseUrl } = getConfig();
  if (!apiBaseUrl) throw new ApiNotConfiguredError();

  const { method = 'GET', body, token, fetchImpl } = options;
  const doFetch = fetchImpl ?? fetch;

  const headers: Record<string, string> = {
    Accept: 'application/json',
  };
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  if (token) headers['Authorization'] = `Bearer ${token}`;

  let response: Response;
  try {
    response = await doFetch(`${apiBaseUrl}${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch (err) {
    throw new ApiError(0, 'network_error', String(err));
  }

  if (response.status === 204) return undefined as T;

  let payload: unknown = null;
  const text = await response.text();
  if (text) {
    try {
      payload = JSON.parse(text);
    } catch {
      payload = null;
    }
  }

  if (!response.ok) {
    throw new ApiError(response.status, errorCode(payload, response.status));
  }
  return payload as T;
}

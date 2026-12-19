import { afterEach, describe, expect, it, vi } from 'vitest';

import { apiRequest, ApiNotConfiguredError } from './client';

function jsonResponse(status: number, body?: unknown): Response {
  return new Response(body === undefined ? '' : JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

afterEach(() => {
  vi.unstubAllEnvs();
});

describe('apiRequest', () => {
  it('attaches the bearer token and JSON body', async () => {
    vi.stubEnv('VITE_API_BASE_URL', 'https://api.example.com');
    const fetchImpl = vi.fn().mockResolvedValue(jsonResponse(200, { ok: true }));

    await apiRequest('/users/me', {
      method: 'POST',
      token: 'tok-123',
      body: { email: 'a@b.c' },
      fetchImpl: fetchImpl as unknown as typeof fetch,
    });

    const [url, init] = fetchImpl.mock.calls[0];
    expect(url).toBe('https://api.example.com/users/me');
    expect(init.method).toBe('POST');
    expect(init.headers.Authorization).toBe('Bearer tok-123');
    expect(init.headers['Content-Type']).toBe('application/json');
    expect(JSON.parse(init.body)).toEqual({ email: 'a@b.c' });
  });

  it('omits Authorization when no token is provided', async () => {
    vi.stubEnv('VITE_API_BASE_URL', 'https://api.example.com');
    const fetchImpl = vi.fn().mockResolvedValue(jsonResponse(200, {}));
    await apiRequest('/health', { fetchImpl: fetchImpl as unknown as typeof fetch });
    const [, init] = fetchImpl.mock.calls[0];
    expect(init.headers.Authorization).toBeUndefined();
  });

  it.each([
    [400, 'bad_request'],
    [401, 'unauthenticated'],
    [403, 'forbidden'],
    [404, 'not_found'],
    [409, 'conflict'],
    [500, 'internal_error'],
  ])('maps HTTP %i to ApiError with code %s', async (status, code) => {
    vi.stubEnv('VITE_API_BASE_URL', 'https://api.example.com');
    const fetchImpl = vi
      .fn()
      .mockResolvedValue(jsonResponse(status, { error: code }));
    await expect(
      apiRequest('/x', { fetchImpl: fetchImpl as unknown as typeof fetch }),
    ).rejects.toMatchObject({ name: 'ApiError', status, code });
  });

  it('returns undefined for 204 responses', async () => {
    vi.stubEnv('VITE_API_BASE_URL', 'https://api.example.com');
    const fetchImpl = vi.fn().mockResolvedValue(new Response(null, { status: 204 }));
    await expect(
      apiRequest('/x', { fetchImpl: fetchImpl as unknown as typeof fetch }),
    ).resolves.toBeUndefined();
  });

  it('surfaces network failures as ApiError status 0', async () => {
    vi.stubEnv('VITE_API_BASE_URL', 'https://api.example.com');
    const fetchImpl = vi.fn().mockRejectedValue(new Error('boom'));
    await expect(
      apiRequest('/x', { fetchImpl: fetchImpl as unknown as typeof fetch }),
    ).rejects.toMatchObject({ status: 0, code: 'network_error' });
  });

  it('throws ApiNotConfiguredError without a base URL', async () => {
    vi.stubEnv('VITE_API_BASE_URL', '');
    await expect(apiRequest('/x')).rejects.toBeInstanceOf(ApiNotConfiguredError);
  });
});

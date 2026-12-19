import { render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

/**
 * Route-guard tests — Cognito and API endpoints mocked. Verifies the
 * protected-route behaviour of the real App router, not real Cognito.
 */

const cognito = vi.hoisted(() => ({
  getAuthUser: vi.fn(),
  getAccessToken: vi.fn(),
  signInUser: vi.fn(),
  signUpUser: vi.fn(),
  confirmSignUpUser: vi.fn(),
  requestPasswordReset: vi.fn(),
  confirmPasswordReset: vi.fn(),
  signOutUser: vi.fn(),
}));

const endpoints = vi.hoisted(() => ({
  getMe: vi.fn(),
  provisionUser: vi.fn(),
}));

vi.mock('./auth/cognito', () => cognito);
vi.mock('./api/endpoints', () => endpoints);

import App from './App';
import { ApiError } from './api/client';

const authedUser = { username: 'a@b.c', userId: 'sub-1' };
const profile = {
  user_id: 'usr-1',
  email: 'a@b.c',
  display_name: 'Alice',
  created_at: '2025-01-01T00:00:00Z',
  email_verified: false,
};

function setPath(path: string) {
  window.history.pushState({}, '', path);
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.stubEnv('VITE_AWS_REGION', 'us-east-1');
  vi.stubEnv('VITE_COGNITO_USER_POOL_ID', 'us-east-1_Test');
  vi.stubEnv('VITE_COGNITO_CLIENT_ID', 'client-123');
  vi.stubEnv('VITE_API_BASE_URL', 'https://api.example.com');
});

describe('route guards', () => {
  it('redirects anonymous visitors from /app to /sign-in', async () => {
    cognito.getAuthUser.mockResolvedValue(null);
    setPath('/app');
    render(<App />);
    await waitFor(() =>
      expect(window.location.pathname).toBe('/sign-in'),
    );
  });

  it('redirects unprovisioned users from /app to /welcome', async () => {
    cognito.getAuthUser.mockResolvedValue(authedUser);
    cognito.getAccessToken.mockResolvedValue('tok');
    endpoints.getMe.mockRejectedValue(new ApiError(401, 'unauthenticated'));
    setPath('/app');
    render(<App />);
    await waitFor(() =>
      expect(window.location.pathname).toBe('/welcome'),
    );
  });

  it('lets provisioned users into /app', async () => {
    cognito.getAuthUser.mockResolvedValue(authedUser);
    cognito.getAccessToken.mockResolvedValue('tok');
    endpoints.getMe.mockResolvedValue(profile);
    setPath('/app');
    render(<App />);
    expect(
      await screen.findByRole('heading', { name: /welcome, alice/i }),
    ).toBeInTheDocument();
    expect(window.location.pathname).toBe('/app');
  });

  it('redirects signed-in users away from /sign-in', async () => {
    cognito.getAuthUser.mockResolvedValue(authedUser);
    cognito.getAccessToken.mockResolvedValue('tok');
    endpoints.getMe.mockResolvedValue(profile);
    setPath('/sign-in');
    render(<App />);
    await waitFor(() => expect(window.location.pathname).toBe('/app'));
  });
});

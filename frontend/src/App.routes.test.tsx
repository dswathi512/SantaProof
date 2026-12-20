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
  // Phase 8B–8D page dependencies — safe defaults for route tests.
  listMyExchanges: vi.fn().mockResolvedValue([]),
  joinExchange: vi.fn(),
  getExchange: vi.fn(),
  createExchange: vi.fn(),
  updateExchangeSettings: vi.fn(),
  transitionExchange: vi.fn(),
  runDraw: vi.fn(),
  listParticipants: vi.fn().mockResolvedValue([]),
  updateParticipantStatus: vi.fn(),
  listRestrictions: vi.fn().mockResolvedValue([]),
  addRestriction: vi.fn(),
  getMyWishlist: vi.fn().mockResolvedValue(null),
  putMyWishlist: vi.fn(),
  deleteMyWishlist: vi.fn(),
  getMyAssignment: vi.fn().mockResolvedValue(null),
  getAssignedWishlist: vi.fn().mockResolvedValue(null),
  getMyGiftProgress: vi.fn().mockResolvedValue(null),
  putMyGiftProgress: vi.fn(),
  getGiftProgressSummary: vi.fn().mockResolvedValue(null),
  listJoinedExchanges: vi.fn().mockResolvedValue([]),
  listNotifications: vi.fn().mockResolvedValue([]),
  markNotificationRead: vi.fn().mockResolvedValue(undefined),
  getRecoveryProposal: vi.fn().mockResolvedValue({ pending: null, history: [] }),
  requestDropout: vi.fn(),
  approveRecovery: vi.fn(),
  rejectRecovery: vi.fn(),
  retryRecovery: vi.fn(),
  redrawExchange: vi.fn(),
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
      await screen.findByRole('heading', { name: /your exchanges/i }),
    ).toBeInTheDocument();
    expect(window.location.pathname).toBe('/app');
  });

  it('reaches the create-exchange and reveal routes when provisioned', async () => {
    cognito.getAuthUser.mockResolvedValue(authedUser);
    cognito.getAccessToken.mockResolvedValue('tok');
    endpoints.getMe.mockResolvedValue(profile);
    endpoints.getExchange.mockResolvedValue({
      exchange_id: 'ex-1',
      name: 'Family Christmas',
      budget_amount: 50,
      currency: 'USD',
      exchange_date: '2025-12-25',
      status: 'closed',
      created_at: '2025-11-01T00:00:00Z',
      organizer_mode: 'organizer_only',
      active_generation: 1,
    });
    endpoints.getMyAssignment.mockResolvedValue({
      exchange_id: 'ex-1',
      generation: 1,
      recipient_participant_id: 'prt-xyz',
    });

    setPath('/app/exchanges/new');
    render(<App />);
    expect(
      await screen.findByRole('heading', {
        name: /plan something magical/i,
      }),
    ).toBeInTheDocument();
  });

  it('reaches the assignment reveal route when provisioned', async () => {
    cognito.getAuthUser.mockResolvedValue(authedUser);
    cognito.getAccessToken.mockResolvedValue('tok');
    endpoints.getMe.mockResolvedValue(profile);
    endpoints.getExchange.mockResolvedValue({
      exchange_id: 'ex-1',
      name: 'Family Christmas',
      budget_amount: 50,
      currency: 'USD',
      exchange_date: '2025-12-25',
      status: 'closed',
      created_at: '2025-11-01T00:00:00Z',
      organizer_mode: 'organizer_only',
      active_generation: 1,
    });
    endpoints.getMyAssignment.mockResolvedValue({
      exchange_id: 'ex-1',
      generation: 1,
      recipient_participant_id: 'prt-xyz',
    });

    setPath('/app/exchanges/ex-1/reveal');
    render(<App />);
    expect(
      await screen.findByText(/christmas surprise is ready/i),
    ).toBeInTheDocument();
    expect(window.location.pathname).toBe('/app/exchanges/ex-1/reveal');
  });

  it('redirects anonymous visitors from /join/:id to /sign-in', async () => {
    cognito.getAuthUser.mockResolvedValue(null);
    setPath('/join/ex-abc123');
    render(<App />);
    await waitFor(() =>
      expect(window.location.pathname).toBe('/sign-in'),
    );
  });

  it('reaches the join-invitation route when provisioned', async () => {
    cognito.getAuthUser.mockResolvedValue(authedUser);
    cognito.getAccessToken.mockResolvedValue('tok');
    endpoints.getMe.mockResolvedValue(profile);
    endpoints.getExchange.mockRejectedValue(
      new ApiError(404, 'exchange_not_found'),
    );
    setPath('/join/ex-abc123');
    render(<App />);
    expect(
      await screen.findByRole('button', { name: /join exchange/i }),
    ).toBeInTheDocument();
    expect(window.location.pathname).toBe('/join/ex-abc123');
    // Opening the link must never join automatically.
    expect(endpoints.joinExchange).not.toHaveBeenCalled();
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

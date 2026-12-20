import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { ReactNode } from 'react';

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
  listMyExchanges: vi.fn(),
  joinExchange: vi.fn(),
  getExchange: vi.fn(),
}));

vi.mock('../auth/cognito', () => cognito);
vi.mock('../api/endpoints', () => endpoints);

import { AuthProvider } from '../auth';
import { ApiError } from '../api/client';
import JoinPage from './JoinPage';
import type { Exchange } from '../types';

const authedUser = { username: 'a@b.c', userId: 'sub-1' };
const profile = {
  user_id: 'usr-1',
  email: 'a@b.c',
  display_name: 'Alice',
  created_at: '2025-01-01T00:00:00Z',
  email_verified: false,
};

const OPEN_EXCHANGE: Exchange = {
  exchange_id: 'ex-abc123',
  name: 'Family Christmas',
  budget_amount: 50,
  currency: 'USD',
  exchange_date: '2025-12-25',
  status: 'open',
  created_at: '2025-11-01T00:00:00Z',
  organizer_mode: 'organizer_and_participant',
  active_generation: null,
};

function renderPage(exchangeId = 'ex-abc123', ui: ReactNode = <JoinPage />) {
  return render(
    <AuthProvider>
      <MemoryRouter initialEntries={[`/join/${exchangeId}`]}>
        <Routes>
          <Route path="/join/:exchangeId" element={ui} />
          <Route
            path="/app/exchanges/:exchangeId"
            element={<div>EXCHANGE DETAIL PAGE</div>}
          />
          <Route path="/app" element={<div>DASHBOARD PAGE</div>} />
        </Routes>
      </MemoryRouter>
    </AuthProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  cognito.getAuthUser.mockResolvedValue(authedUser);
  cognito.getAccessToken.mockResolvedValue('tok');
  endpoints.getMe.mockResolvedValue(profile);
});

describe('JoinPage', () => {
  it('shows exchange details when the API authorizes the read', async () => {
    endpoints.getExchange.mockResolvedValue(OPEN_EXCHANGE);
    renderPage();
    expect(await screen.findByText('Family Christmas')).toBeInTheDocument();
    expect(screen.getByText('Open')).toBeInTheDocument();
    expect(screen.getByText('ex-abc123')).toBeInTheDocument();
    expect(endpoints.joinExchange).not.toHaveBeenCalled();
  });

  it('shows a private-generic card when details are not authorized', async () => {
    endpoints.getExchange.mockRejectedValue(
      new ApiError(404, 'exchange_not_found'),
    );
    renderPage();
    expect(
      await screen.findByText(/details are private until you join/i),
    ).toBeInTheDocument();
    expect(screen.getByText('ex-abc123')).toBeInTheDocument();
    expect(screen.queryByText('Family Christmas')).not.toBeInTheDocument();
  });

  it('requires an explicit click before joining', async () => {
    endpoints.getExchange.mockRejectedValue(
      new ApiError(404, 'exchange_not_found'),
    );
    endpoints.joinExchange.mockResolvedValue({
      participant_id: 'prt-1',
      exchange_id: 'ex-abc123',
      participation_status: 'joined',
      joined_at: '2025-11-02T00:00:00Z',
    });
    renderPage();
    await screen.findByText(/details are private until you join/i);
    expect(endpoints.joinExchange).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: /join exchange/i }));
    await waitFor(() =>
      expect(endpoints.joinExchange).toHaveBeenCalledWith('tok', 'ex-abc123'),
    );
    expect(await screen.findByText('EXCHANGE DETAIL PAGE')).toBeInTheDocument();
  });

  it('shows a closed-exchange message on 409', async () => {
    endpoints.getExchange.mockRejectedValue(
      new ApiError(404, 'exchange_not_found'),
    );
    endpoints.joinExchange.mockRejectedValue(
      new ApiError(409, 'exchange_not_accepting_participants'),
    );
    renderPage();
    await screen.findByText(/details are private until you join/i);
    fireEvent.click(screen.getByRole('button', { name: /join exchange/i }));
    expect(
      await screen.findByText(/closed to new participants/i),
    ).toBeInTheDocument();
  });

  it('shows the organizer-only restriction on 403', async () => {
    endpoints.getExchange.mockRejectedValue(
      new ApiError(404, 'exchange_not_found'),
    );
    endpoints.joinExchange.mockRejectedValue(
      new ApiError(403, 'unauthorized'),
    );
    renderPage();
    await screen.findByText(/details are private until you join/i);
    fireEvent.click(screen.getByRole('button', { name: /join exchange/i }));
    expect(
      await screen.findByText(/organize-only exchange cannot join/i),
    ).toBeInTheDocument();
  });

  it('shows an invalid-link message on 404', async () => {
    endpoints.getExchange.mockRejectedValue(
      new ApiError(404, 'exchange_not_found'),
    );
    endpoints.joinExchange.mockRejectedValue(
      new ApiError(404, 'exchange_not_found'),
    );
    renderPage();
    await screen.findByText(/details are private until you join/i);
    fireEvent.click(screen.getByRole('button', { name: /join exchange/i }));
    expect(
      await screen.findByText(/invitation link is invalid/i),
    ).toBeInTheDocument();
  });

  it('navigates to the exchange when already a participant', async () => {
    endpoints.getExchange.mockRejectedValue(
      new ApiError(404, 'exchange_not_found'),
    );
    endpoints.joinExchange.mockRejectedValue(
      new ApiError(409, 'duplicate_participation'),
    );
    renderPage();
    await screen.findByText(/details are private until you join/i);
    fireEvent.click(screen.getByRole('button', { name: /join exchange/i }));
    expect(await screen.findByText('EXCHANGE DETAIL PAGE')).toBeInTheDocument();
  });

  it('shows a network error message', async () => {
    endpoints.getExchange.mockRejectedValue(
      new ApiError(404, 'exchange_not_found'),
    );
    endpoints.joinExchange.mockRejectedValue(
      new ApiError(0, 'network_error', 'fetch failed'),
    );
    renderPage();
    await screen.findByText(/details are private until you join/i);
    fireEvent.click(screen.getByRole('button', { name: /join exchange/i }));
    expect(
      await screen.findByText(/network problem/i),
    ).toBeInTheDocument();
  });
});

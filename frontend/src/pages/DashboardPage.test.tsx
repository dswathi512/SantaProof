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
  createExchange: vi.fn(),
  updateExchangeSettings: vi.fn(),
  transitionExchange: vi.fn(),
  runDraw: vi.fn(),
  listParticipants: vi.fn(),
  updateParticipantStatus: vi.fn(),
  listRestrictions: vi.fn(),
  addRestriction: vi.fn(),
  listJoinedExchanges: vi.fn(),
  listNotifications: vi.fn(),
  markNotificationRead: vi.fn(),
}));

vi.mock('../auth/cognito', () => cognito);
vi.mock('../api/endpoints', () => endpoints);

import { AuthProvider } from '../auth';
import { ApiError } from '../api/client';
import DashboardPage from './DashboardPage';
import type { Exchange } from '../types';

const authedUser = { username: 'a@b.c', userId: 'sub-1' };
const profile = {
  user_id: 'usr-1',
  email: 'a@b.c',
  display_name: 'Alice',
  created_at: '2025-01-01T00:00:00Z',
  email_verified: false,
};

const EXCHANGE: Exchange = {
  exchange_id: 'ex-abc123',
  name: 'Family Christmas',
  budget_amount: 50,
  currency: 'USD',
  exchange_date: '2025-12-25',
  status: 'open',
  created_at: '2025-11-01T00:00:00Z',
  organizer_mode: 'organizer_only',
  active_generation: null,
};

function renderPage(ui: ReactNode = <DashboardPage />) {
  return render(
    <AuthProvider>
      <MemoryRouter initialEntries={['/app']}>
        <Routes>
          <Route path="/app" element={ui} />
          <Route
            path="/app/exchanges/new"
            element={<div>CREATE EXCHANGE PAGE</div>}
          />
          <Route
            path="/app/exchanges/:exchangeId"
            element={<div>EXCHANGE DETAIL PAGE</div>}
          />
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
  endpoints.listJoinedExchanges.mockResolvedValue([]);
  endpoints.listNotifications.mockResolvedValue([]);
  endpoints.markNotificationRead.mockResolvedValue(undefined);
});

describe('DashboardPage', () => {
  it('shows loading then the populated exchange list', async () => {
    endpoints.listMyExchanges.mockResolvedValue([EXCHANGE]);
    renderPage();
    expect(await screen.findByText('Family Christmas')).toBeInTheDocument();
    expect(screen.getByText('Organizer')).toBeInTheDocument();
    expect(screen.getByText('Open')).toBeInTheDocument();
    expect(endpoints.listMyExchanges).toHaveBeenCalledWith('tok');
  });

  it('shows the empty state with a create action', async () => {
    endpoints.listMyExchanges.mockResolvedValue([]);
    renderPage();
    expect(
      await screen.findByText('Your Christmas story starts here.'),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('link', { name: /create your first exchange/i }),
    ).toHaveAttribute('href', '/app/exchanges/new');
  });

  it('shows an error state and retries successfully', async () => {
    endpoints.listMyExchanges
      .mockRejectedValueOnce(new ApiError(500, 'internal_error'))
      .mockResolvedValueOnce([EXCHANGE]);
    renderPage();
    expect(
      await screen.findByText(/couldn't load your exchanges/i),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /try again/i }));
    expect(await screen.findByText('Family Christmas')).toBeInTheDocument();
  });

  it('joins an exchange by ID and navigates to its detail page', async () => {
    endpoints.listMyExchanges.mockResolvedValue([]);
    endpoints.joinExchange.mockResolvedValue({
      participant_id: 'prt-1',
      exchange_id: 'ex-abc123',
      participation_status: 'joined',
      joined_at: '2025-11-02T00:00:00Z',
    });
    renderPage();
    await screen.findByText('Your Christmas story starts here.');
    fireEvent.change(screen.getByLabelText(/exchange id/i), {
      target: { value: 'ex-abc123' },
    });
    fireEvent.click(screen.getByRole('button', { name: /join exchange/i }));
    await waitFor(() =>
      expect(endpoints.joinExchange).toHaveBeenCalledWith('tok', 'ex-abc123'),
    );
    expect(await screen.findByText('EXCHANGE DETAIL PAGE')).toBeInTheDocument();
  });

  it('lists joined exchanges separately with the participant role', async () => {
    endpoints.listMyExchanges.mockResolvedValue([EXCHANGE]);
    endpoints.listJoinedExchanges.mockResolvedValue([
      { ...EXCHANGE, exchange_id: 'ex-joined1', name: 'Office Kris Kringle' },
    ]);
    renderPage();
    expect(await screen.findByText('Family Christmas')).toBeInTheDocument();
    expect(await screen.findByText('Office Kris Kringle')).toBeInTheDocument();
    expect(screen.getByText('Exchanges I organize')).toBeInTheDocument();
    expect(screen.getByText('Exchanges I have joined')).toBeInTheDocument();
    expect(screen.getByText('Participant')).toBeInTheDocument();
    expect(endpoints.listJoinedExchanges).toHaveBeenCalledWith('tok');
  });

  it('deduplicates an exchange the user organizes AND joined', async () => {
    endpoints.listMyExchanges.mockResolvedValue([EXCHANGE]);
    endpoints.listJoinedExchanges.mockResolvedValue([EXCHANGE]);
    renderPage();
    expect(await screen.findByText('Family Christmas')).toBeInTheDocument();
    // One card only — organized wins, no duplicate in joined section.
    expect(screen.getAllByText('Family Christmas')).toHaveLength(1);
    expect(
      screen.queryByText('Exchanges I have joined'),
    ).not.toBeInTheDocument();
  });

  it('still renders organized exchanges when the joined endpoint fails', async () => {
    endpoints.listMyExchanges.mockResolvedValue([EXCHANGE]);
    endpoints.listJoinedExchanges.mockRejectedValue(
      new ApiError(404, 'not_found'),
    );
    renderPage();
    expect(await screen.findByText('Family Christmas')).toBeInTheDocument();
  });

  it('shows a generic notification and marks it read on click', async () => {
    endpoints.listMyExchanges.mockResolvedValue([EXCHANGE]);
    endpoints.listNotifications.mockResolvedValue([
      {
        notification_id: 'ntf-1',
        user_id: 'usr-1',
        exchange_id: 'ex-abc123',
        kind: 'assignment_updated',
        generation: 2,
        created_at: '2025-12-01T00:00:00Z',
        read_at: null,
      },
    ]);
    renderPage();
    const link = await screen.findByRole('link', {
      name: /your secret santa assignment has been updated/i,
    });
    // Generic text only — no recipient, giver or diagnostic details.
    expect(link).toHaveTextContent('Family Christmas');
    fireEvent.click(link);
    await waitFor(() =>
      expect(endpoints.markNotificationRead).toHaveBeenCalledWith(
        'tok',
        'ntf-1',
      ),
    );
  });

  it('does not render the notifications section when there are none', async () => {
    endpoints.listMyExchanges.mockResolvedValue([EXCHANGE]);
    endpoints.listNotifications.mockResolvedValue([]);
    renderPage();
    await screen.findByText('Family Christmas');
    expect(screen.queryByText('Notifications')).not.toBeInTheDocument();
  });

  it('surfaces a duplicate-participation error on join', async () => {
    endpoints.listMyExchanges.mockResolvedValue([]);
    endpoints.joinExchange.mockRejectedValue(
      new ApiError(409, 'duplicate_participation'),
    );
    renderPage();
    await screen.findByText('Your Christmas story starts here.');
    fireEvent.change(screen.getByLabelText(/exchange id/i), {
      target: { value: 'ex-abc123' },
    });
    fireEvent.click(screen.getByRole('button', { name: /join exchange/i }));
    expect(
      await screen.findByText(/already in that exchange/i),
    ).toBeInTheDocument();
  });
});

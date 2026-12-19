import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';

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
}));

vi.mock('../auth/cognito', () => cognito);
vi.mock('../api/endpoints', () => endpoints);

import { AuthProvider } from '../auth';
import { ApiError } from '../api/client';
import ExchangeDetailPage from './ExchangeDetailPage';
import type { Exchange, Participant } from '../types';

const authedUser = { username: 'a@b.c', userId: 'sub-1' };
const profile = {
  user_id: 'usr-1',
  email: 'a@b.c',
  display_name: 'Alice',
  created_at: '2025-01-01T00:00:00Z',
  email_verified: false,
};

const DRAFT_EXCHANGE: Exchange = {
  exchange_id: 'ex-abc123',
  name: 'Family Christmas',
  budget_amount: 50,
  currency: 'USD',
  exchange_date: '2025-12-25',
  status: 'draft',
  created_at: '2025-11-01T00:00:00Z',
  organizer_mode: 'organizer_only',
  active_generation: null,
};

const PARTICIPANTS: Participant[] = [
  {
    participant_id: 'prt-aaaa1111',
    exchange_id: 'ex-abc123',
    participation_status: 'joined',
    joined_at: '2025-11-02T00:00:00Z',
  },
  {
    participant_id: 'prt-bbbb2222',
    exchange_id: 'ex-abc123',
    participation_status: 'dropped_out',
    joined_at: '2025-11-03T00:00:00Z',
  },
];

function renderPage(exchangeId = 'ex-abc123') {
  return render(
    <AuthProvider>
      <MemoryRouter initialEntries={[`/app/exchanges/${exchangeId}`]}>
        <Routes>
          <Route
            path="/app/exchanges/:exchangeId"
            element={<ExchangeDetailPage />}
          />
          <Route path="/app" element={<div>DASHBOARD PAGE</div>} />
        </Routes>
      </MemoryRouter>
    </AuthProvider>,
  );
}

function organizerSetup(exchange: Exchange = DRAFT_EXCHANGE) {
  endpoints.getExchange.mockResolvedValue(exchange);
  endpoints.listMyExchanges.mockResolvedValue([exchange]);
  endpoints.listParticipants.mockResolvedValue(PARTICIPANTS);
  // Organizer-only actors get 403 on restrictions.
  endpoints.listRestrictions.mockRejectedValue(new ApiError(403, 'unauthorized'));
}

function participantSetup(exchange: Exchange = { ...DRAFT_EXCHANGE, status: 'open' }) {
  endpoints.getExchange.mockResolvedValue(exchange);
  endpoints.listMyExchanges.mockResolvedValue([]);
  endpoints.listParticipants.mockResolvedValue(PARTICIPANTS);
  endpoints.listRestrictions.mockResolvedValue([
    {
      exchange_id: 'ex-abc123',
      giver_id: 'prt-aaaa1111',
      recipient_id: 'prt-bbbb2222',
    },
  ]);
}

beforeEach(() => {
  vi.clearAllMocks();
  cognito.getAuthUser.mockResolvedValue(authedUser);
  cognito.getAccessToken.mockResolvedValue('tok');
  endpoints.getMe.mockResolvedValue(profile);
});

describe('ExchangeDetailPage — organizer', () => {
  it('shows exchange info, roster and organizer controls', async () => {
    organizerSetup();
    renderPage();
    expect(
      await screen.findByRole('heading', { name: 'Family Christmas' }),
    ).toBeInTheDocument();
    expect(screen.getByText('Organizer')).toBeInTheDocument();
    expect(screen.getByText(/1 joined/)).toBeInTheDocument();
    // Draft lifecycle offers "Open exchange" + edit settings.
    expect(
      screen.getByRole('button', { name: /open exchange/i }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: /edit settings/i }),
    ).toBeInTheDocument();
    // Roster shows participant status badges.
    expect(screen.getByText('Joined')).toBeInTheDocument();
    expect(screen.getByText('Dropped out')).toBeInTheDocument();
  });

  it('transitions the exchange lifecycle', async () => {
    organizerSetup();
    endpoints.transitionExchange.mockResolvedValue({
      ...DRAFT_EXCHANGE,
      status: 'open',
    });
    renderPage();
    fireEvent.click(
      await screen.findByRole('button', { name: /open exchange/i }),
    );
    await waitFor(() =>
      expect(endpoints.transitionExchange).toHaveBeenCalledWith(
        'tok',
        'ex-abc123',
        'open',
      ),
    );
    expect(await screen.findByText('Open')).toBeInTheDocument();
  });

  it('runs the draw on an OPEN exchange without a generation', async () => {
    organizerSetup({ ...DRAFT_EXCHANGE, status: 'open' });
    endpoints.runDraw.mockResolvedValue({
      ...DRAFT_EXCHANGE,
      status: 'closed',
      active_generation: 1,
    });
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    renderPage();
    fireEvent.click(
      await screen.findByRole('button', { name: /run the draw/i }),
    );
    await waitFor(() =>
      expect(endpoints.runDraw).toHaveBeenCalledWith('tok', 'ex-abc123'),
    );
    expect(await screen.findByText('Draw complete')).toBeInTheDocument();
  });

  it('removes a participant after confirmation', async () => {
    organizerSetup();
    endpoints.updateParticipantStatus.mockResolvedValue({
      ...PARTICIPANTS[0],
      participation_status: 'removed',
    });
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    renderPage();
    const removeButtons = await screen.findAllByRole('button', {
      name: /remove/i,
    });
    fireEvent.click(removeButtons[0]);
    await waitFor(() =>
      expect(endpoints.updateParticipantStatus).toHaveBeenCalledWith(
        'tok',
        'ex-abc123',
        'prt-aaaa1111',
        'removed',
      ),
    );
  });
});

describe('ExchangeDetailPage — participant', () => {
  it('shows roster and own restrictions without organizer controls', async () => {
    participantSetup();
    renderPage();
    expect(
      await screen.findByRole('heading', { name: 'Family Christmas' }),
    ).toBeInTheDocument();
    expect(screen.getByText('Participant')).toBeInTheDocument();
    expect(
      screen.queryByRole('button', { name: /open exchange/i }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole('button', { name: /edit settings/i }),
    ).not.toBeInTheDocument();
    // Own restriction listed.
    expect(
      await screen.findByText(/cannot buy for participant/i),
    ).toBeInTheDocument();
  });
});

describe('ExchangeDetailPage — edge states', () => {
  it('shows a not-found state on 404', async () => {
    endpoints.getExchange.mockRejectedValue(new ApiError(404, 'exchange_not_found'));
    endpoints.listMyExchanges.mockResolvedValue([]);
    renderPage('ex-missing');
    expect(
      await screen.findByText(/isn't available/i),
    ).toBeInTheDocument();
  });

  it('shows an error state with retry on failure', async () => {
    endpoints.getExchange.mockRejectedValue(new ApiError(500, 'internal_error'));
    renderPage();
    expect(
      await screen.findByText(/couldn't load this exchange/i),
    ).toBeInTheDocument();
  });
});

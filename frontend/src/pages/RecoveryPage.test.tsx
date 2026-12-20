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
  getExchange: vi.fn(),
  listMyExchanges: vi.fn(),
  listParticipants: vi.fn(),
  requestDropout: vi.fn(),
  approveRecovery: vi.fn(),
  rejectRecovery: vi.fn(),
  retryRecovery: vi.fn(),
  getRecoveryProposal: vi.fn(),
  redrawExchange: vi.fn(),
}));

vi.mock('../auth/cognito', () => cognito);
vi.mock('../api/endpoints', () => endpoints);

import { AuthProvider } from '../auth';
import { ApiError } from '../api/client';
import RecoveryPage from './RecoveryPage';
import type { Exchange, Participant, RecoveryResult } from '../types';

const authedUser = { username: 'a@b.c', userId: 'sub-1' };
const profile = {
  user_id: 'usr-1',
  email: 'a@b.c',
  display_name: 'Alice',
  created_at: '2025-01-01T00:00:00Z',
  email_verified: false,
};

const CLOSED_EXCHANGE: Exchange = {
  exchange_id: 'ex-abc123',
  name: 'Family Christmas',
  budget_amount: 50,
  currency: 'USD',
  exchange_date: '2025-12-25',
  status: 'closed',
  created_at: '2025-11-01T00:00:00Z',
  organizer_mode: 'organizer_only',
  active_generation: 1,
};

const ROSTER: Participant[] = [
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

const RESULT: RecoveryResult = {
  status: 'requires_approval',
  generation: 2,
  privacy_risk: 'low',
  purchase_disruption: 'low',
  changed_count: 2,
  gift_issues: [],
  privacy_exceptions: [],
  requires_organizer_approval: true,
};

function renderPage() {
  return render(
    <AuthProvider>
      <MemoryRouter initialEntries={['/app/exchanges/ex-abc123/recovery']}>
        <Routes>
          <Route
            path="/app/exchanges/:exchangeId/recovery"
            element={<RecoveryPage />}
          />
          <Route
            path="/app/exchanges/:exchangeId"
            element={<div>EXCHANGE DETAIL</div>}
          />
        </Routes>
      </MemoryRouter>
    </AuthProvider>,
  );
}

function participantSetup(exchange: Exchange = CLOSED_EXCHANGE) {
  endpoints.getExchange.mockResolvedValue(exchange);
  endpoints.listMyExchanges.mockResolvedValue([]);
  endpoints.listParticipants.mockResolvedValue(ROSTER);
}

const PENDING_PROPOSAL = {
  proposal_id: 'prop-1',
  attempt: 1,
  status: 'pending' as const,
  dropped_participant_id: 'prt-bbbb2222',
  base_generation: 1,
  plan_generation: 2,
  changed_count: 2,
  privacy_risk: 'low' as const,
  purchase_disruption: 'low' as const,
  requires_organizer_approval: true,
  result: RESULT,
  created_at: '2025-11-20T00:00:00Z',
};

function organizerSetup(exchange: Exchange = CLOSED_EXCHANGE) {
  endpoints.getExchange.mockResolvedValue(exchange);
  endpoints.listMyExchanges.mockResolvedValue([exchange]);
  endpoints.listParticipants.mockResolvedValue(ROSTER);
  endpoints.getRecoveryProposal.mockResolvedValue({
    pending: PENDING_PROPOSAL,
    history: [],
  });
}

beforeEach(() => {
  vi.clearAllMocks();
  cognito.getAuthUser.mockResolvedValue(authedUser);
  cognito.getAccessToken.mockResolvedValue('tok');
  endpoints.getMe.mockResolvedValue(profile);
  endpoints.getRecoveryProposal.mockResolvedValue({
    pending: null,
    history: [],
  });
});

describe('RecoveryPage — participant dropout', () => {
  it('explains dropout and requires confirmation before submitting', async () => {
    participantSetup();
    renderPage();
    expect(
      await screen.findByText(/can.t take part this year/i),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: /leave this exchange/i }),
    ).toBeInTheDocument();
    expect(endpoints.requestDropout).not.toHaveBeenCalled();
  });

  it('submits a self-service dropout with no participant ID', async () => {
    participantSetup();
    endpoints.requestDropout.mockResolvedValue(RESULT);
    renderPage();
    fireEvent.click(
      await screen.findByRole('button', { name: /leave this exchange/i }),
    );
    fireEvent.click(
      await screen.findByRole('button', { name: /yes, drop out/i }),
    );
    await waitFor(() =>
      // Only token + exchange id — the backend resolves the actor.
      expect(endpoints.requestDropout).toHaveBeenCalledWith(
        'tok',
        'ex-abc123',
      ),
    );
    expect(endpoints.requestDropout).toHaveBeenCalledTimes(1);
    expect(
      await screen.findByText(/waiting for organizer approval/i),
    ).toBeInTheDocument();
    expect(screen.getByText(/generation 2/i)).toBeInTheDocument();
  });

  it('shows a pending-proposal conflict without pretending success', async () => {
    participantSetup();
    endpoints.requestDropout.mockRejectedValue(
      new ApiError(409, 'recovery_pending'),
    );
    renderPage();
    fireEvent.click(
      await screen.findByRole('button', { name: /leave this exchange/i }),
    );
    fireEvent.click(
      await screen.findByRole('button', { name: /yes, drop out/i }),
    );
    expect(
      await screen.findByText(/already waiting for the organizer/i),
    ).toBeInTheDocument();
  });

  it('hides dropout until the draw has run', async () => {
    participantSetup({ ...CLOSED_EXCHANGE, status: 'open', active_generation: null });
    renderPage();
    expect(
      await screen.findByText(/dropout opens once the draw has run/i),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole('button', { name: /leave this exchange/i }),
    ).not.toBeInTheDocument();
  });
});

describe('RecoveryPage — organizer', () => {
  it('approves a pending recovery proposal', async () => {
    organizerSetup();
    endpoints.approveRecovery.mockResolvedValue({
      ...RESULT,
      status: 'success',
      requires_organizer_approval: false,
    });
    renderPage();
    fireEvent.click(
      await screen.findByRole('button', { name: /approve pending recovery/i }),
    );
    await waitFor(() =>
      expect(endpoints.approveRecovery).toHaveBeenCalledWith(
        'tok',
        'ex-abc123',
      ),
    );
    expect(
      await screen.findByText(/recovery complete/i),
    ).toBeInTheDocument();
  });

  it('rejects a proposal and shows confirmation', async () => {
    organizerSetup();
    endpoints.rejectRecovery.mockResolvedValue(undefined);
    renderPage();
    fireEvent.click(
      await screen.findByRole('button', { name: /reject proposal/i }),
    );
    await waitFor(() =>
      expect(endpoints.rejectRecovery).toHaveBeenCalledWith(
        'tok',
        'ex-abc123',
      ),
    );
    expect(
      await screen.findByText(/current draw stays active/i),
    ).toBeInTheDocument();
  });

  it('retries recovery for a dropped participant from the roster', async () => {
    organizerSetup();
    endpoints.retryRecovery.mockResolvedValue(RESULT);
    renderPage();
    const select = await screen.findByLabelText(/participant/i);
    fireEvent.change(select, { target: { value: 'prt-bbbb2222' } });
    fireEvent.click(screen.getByRole('button', { name: /retry recovery/i }));
    await waitFor(() =>
      expect(endpoints.retryRecovery).toHaveBeenCalledWith(
        'tok',
        'ex-abc123',
        'prt-bbbb2222',
      ),
    );
  });

  it('explains a stale proposal instead of failing silently', async () => {
    organizerSetup();
    endpoints.approveRecovery.mockRejectedValue(
      new ApiError(409, 'stale_proposal'),
    );
    renderPage();
    fireEvent.click(
      await screen.findByRole('button', { name: /approve pending recovery/i }),
    );
    expect(
      await screen.findByText(/out of date/i),
    ).toBeInTheDocument();
  });

  it('shows no-pending-proposal error when nothing awaits approval', async () => {
    organizerSetup();
    endpoints.approveRecovery.mockRejectedValue(
      new ApiError(409, 'no_pending_recovery'),
    );
    renderPage();
    fireEvent.click(
      await screen.findByRole('button', { name: /approve pending recovery/i }),
    );
    expect(
      await screen.findByText(/no pending recovery proposal/i),
    ).toBeInTheDocument();
  });

  it('runs a manual full redraw after confirmation', async () => {
    organizerSetup();
    endpoints.getRecoveryProposal.mockResolvedValue({
      pending: null,
      history: [],
    });
    endpoints.redrawExchange.mockResolvedValue({
      ...CLOSED_EXCHANGE,
      active_generation: 3,
    });
    renderPage();
    fireEvent.click(
      await screen.findByRole('button', { name: /run full redraw/i }),
    );
    expect(endpoints.redrawExchange).not.toHaveBeenCalled();
    fireEvent.click(
      await screen.findByRole('button', { name: /confirm redraw/i }),
    );
    await waitFor(() =>
      expect(endpoints.redrawExchange).toHaveBeenCalledWith(
        'tok',
        'ex-abc123',
      ),
    );
    expect(
      await screen.findByText(/full redraw complete/i),
    ).toBeInTheDocument();
  });

  it('hides the redraw control while a proposal is pending', async () => {
    organizerSetup(); // pending proposal set
    renderPage();
    await screen.findByRole('button', {
      name: /approve pending recovery/i,
    });
    expect(
      screen.queryByRole('button', { name: /run full redraw/i }),
    ).not.toBeInTheDocument();
  });

  it('does not show the participant dropout section to organizer-only users', async () => {
    organizerSetup();
    renderPage();
    await screen.findByRole('button', { name: /approve pending recovery/i });
    expect(
      screen.queryByRole('button', { name: /leave this exchange/i }),
    ).not.toBeInTheDocument();
  });
});

describe('RecoveryPage — proposal visibility', () => {
  it('shows the pending proposal details to the organizer', async () => {
    organizerSetup();
    renderPage();
    expect(await screen.findByText(/proposal pending/i)).toBeInTheDocument();
    expect(screen.getByText(/attempt 1/i)).toBeInTheDocument();
    expect(screen.getByText(/plan generation 2/i)).toBeInTheDocument();
    expect(screen.getByText(/privacy risk: low/i)).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: /approve pending recovery/i }),
    ).toBeEnabled();
    expect(endpoints.getRecoveryProposal).toHaveBeenCalledWith(
      'tok',
      'ex-abc123',
    );
  });

  it('hides approve/reject when no proposal is pending', async () => {
    organizerSetup();
    endpoints.getRecoveryProposal.mockResolvedValue({
      pending: null,
      history: [],
    });
    renderPage();
    expect(
      await screen.findByText(/no recovery proposal is waiting/i),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole('button', { name: /approve pending recovery/i }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole('button', { name: /reject proposal/i }),
    ).not.toBeInTheDocument();
  });

  it('shows safe recovery history entries', async () => {
    organizerSetup();
    endpoints.getRecoveryProposal.mockResolvedValue({
      pending: null,
      history: [
        {
          exchange_id: 'ex-abc123',
          proposal_id: 'prop-0',
          attempt: 1,
          status: 'activated',
          dropped_participant_id: 'prt-bbbb2222',
          base_version: 3,
          base_generation: 1,
          result: { ...RESULT, status: 'success', generation: 2 },
          created_at: '2025-11-19T00:00:00Z',
          resolved_at: '2025-11-19T01:00:00Z',
          roster_version: 4,
        },
      ],
    });
    renderPage();
    expect(await screen.findByText(/recovery history/i)).toBeInTheDocument();
    expect(screen.getByText(/activated/i)).toBeInTheDocument();
    expect(screen.getByText(/generation 1 → 2/i)).toBeInTheDocument();
  });

  it('never requests proposal data for participants', async () => {
    participantSetup();
    renderPage();
    await screen.findByText(/can.t take part this year/i);
    expect(endpoints.getRecoveryProposal).not.toHaveBeenCalled();
  });
});

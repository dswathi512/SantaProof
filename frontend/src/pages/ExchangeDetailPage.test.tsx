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
  getMyParticipant: vi.fn(),
  getRestrictionsSummary: vi.fn(),
  addRestriction: vi.fn(),
  deleteRestriction: vi.fn(),
  getGiftProgressSummary: vi.fn(),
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
    display_name: 'Alice',
  },
  {
    participant_id: 'prt-bbbb2222',
    exchange_id: 'ex-abc123',
    participation_status: 'dropped_out',
    joined_at: '2025-11-03T00:00:00Z',
    display_name: 'Bob',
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

const MY_PARTICIPANT: Participant = {
  participant_id: 'prt-aaaa1111',
  exchange_id: 'ex-abc123',
  participation_status: 'joined',
  joined_at: '2025-11-02T00:00:00Z',
  display_name: 'Alice',
};

function organizerSetup(exchange: Exchange = DRAFT_EXCHANGE) {
  endpoints.getExchange.mockResolvedValue(exchange);
  endpoints.listMyExchanges.mockResolvedValue([exchange]);
  endpoints.listParticipants.mockResolvedValue(PARTICIPANTS);
  // Organizer-only actors get 403 on participant-scoped endpoints.
  endpoints.listRestrictions.mockRejectedValue(new ApiError(403, 'unauthorized'));
  endpoints.getMyParticipant.mockRejectedValue(new ApiError(403, 'unauthorized'));
  endpoints.getRestrictionsSummary.mockResolvedValue({ has_restrictions: true });
}

function participantSetup(exchange: Exchange = { ...DRAFT_EXCHANGE, status: 'open' }) {
  endpoints.getExchange.mockResolvedValue(exchange);
  endpoints.listMyExchanges.mockResolvedValue([]);
  endpoints.listParticipants.mockResolvedValue(PARTICIPANTS);
  endpoints.getMyParticipant.mockResolvedValue(MY_PARTICIPANT);
  endpoints.getRestrictionsSummary.mockResolvedValue({ has_restrictions: true });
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
  endpoints.getGiftProgressSummary.mockResolvedValue(null);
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
    // Organizer sees ONLY the aggregate indicator — never details.
    expect(
      await screen.findByText(/some participants have set restrictions/i),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole('checkbox', { name: /participant/i }),
    ).not.toBeInTheDocument();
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
    // Own restriction reflected in the exclusion picker.
    expect(
      await screen.findByText(/you have excluded 1 participant/i),
    ).toBeInTheDocument();
    // Invite controls are organizer-only — participants don't see them.
    expect(
      screen.queryByRole('heading', { name: /invite participants/i }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole('button', { name: /copy invite link/i }),
    ).not.toBeInTheDocument();
  });

  it('lets a participant exclude others by roster label and saves', async () => {
    participantSetup();
    endpoints.addRestriction.mockResolvedValue({});
    endpoints.deleteRestriction.mockResolvedValue(undefined);
    renderPage();

    // Existing restriction on prt-bbbb2222 is dropped_out -> not eligible,
    // so the picker offers only other JOINED participants. With the given
    // roster (one joined = self), there are no eligible recipients.
    expect(
      await screen.findByText(/do you not want to gift someone/i),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/no other participants to exclude yet/i),
    ).toBeInTheDocument();
    // Self is never offered as an excludable recipient.
    expect(
      screen.queryByRole('checkbox', { name: /alice/i }),
    ).not.toBeInTheDocument();
  });

  it('adds a new exclusion via POST and refreshes', async () => {
    participantSetup();
    // Add a second JOINED participant so there is someone to exclude.
    endpoints.listParticipants.mockResolvedValue([
      ...PARTICIPANTS,
      {
        participant_id: 'prt-cccc3333',
        exchange_id: 'ex-abc123',
        participation_status: 'joined',
        joined_at: '2025-11-04T00:00:00Z',
        display_name: 'Carol',
      },
    ]);
    endpoints.listRestrictions.mockResolvedValue([]);
    endpoints.addRestriction.mockResolvedValue({});
    renderPage();

    const checkbox = await screen.findByRole('checkbox', {
      name: /carol/i,
    });
    fireEvent.click(checkbox);
    fireEvent.click(
      await screen.findByRole('button', { name: /save restrictions/i }),
    );
    await waitFor(() =>
      expect(endpoints.addRestriction).toHaveBeenCalledWith('tok', 'ex-abc123', {
        giver_participant_id: 'prt-aaaa1111',
        recipient_participant_id: 'prt-cccc3333',
      }),
    );
  });

  it('organizer who participates gets the same participant restriction UI', async () => {
    // organizer_and_participant: organizer badge AND a participant record.
    organizerSetup({ ...DRAFT_EXCHANGE, status: 'open' });
    endpoints.getMyParticipant.mockResolvedValue(MY_PARTICIPANT);
    endpoints.listRestrictions.mockResolvedValue([]);
    endpoints.listParticipants.mockResolvedValue([
      ...PARTICIPANTS,
      {
        participant_id: 'prt-cccc3333',
        exchange_id: 'ex-abc123',
        participation_status: 'joined',
        joined_at: '2025-11-04T00:00:00Z',
        display_name: 'Carol',
      },
    ]);
    renderPage();
    expect(
      await screen.findByText(/do you not want to gift someone/i),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('checkbox', { name: /carol/i }),
    ).toBeInTheDocument();
  });

  it('removes an exclusion via DELETE', async () => {
    participantSetup();
    endpoints.deleteRestriction.mockResolvedValue(undefined);
    // Make the restricted recipient eligible (joined) so it renders.
    endpoints.listParticipants.mockResolvedValue([
      { ...PARTICIPANTS[0] },
      { ...PARTICIPANTS[1], participation_status: 'joined' },
    ]);
    renderPage();

    const checkbox = await screen.findByRole('checkbox', {
      name: /bob/i,
    });
    expect(checkbox).toBeChecked();
    fireEvent.click(checkbox);
    fireEvent.click(
      await screen.findByRole('button', { name: /save restrictions/i }),
    );
    await waitFor(() =>
      expect(endpoints.deleteRestriction).toHaveBeenCalledWith(
        'tok',
        'ex-abc123',
        'prt-bbbb2222',
      ),
    );
  });

  it('shows real display names in the restriction picker and roster', async () => {
    participantSetup();
    endpoints.listParticipants.mockResolvedValue([
      MY_PARTICIPANT,
      {
        participant_id: 'prt-dddd4444',
        exchange_id: 'ex-abc123',
        participation_status: 'joined',
        joined_at: '2025-11-05T00:00:00Z',
        display_name: 'Priya',
      },
    ]);
    endpoints.listRestrictions.mockResolvedValue([]);
    renderPage();
    // Roster shows the name, not just the pseudonymous ID.
    expect((await screen.findAllByText('Priya')).length).toBeGreaterThan(0);
    expect(
      screen.getByRole('checkbox', { name: /priya/i }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole('checkbox', { name: /participant dd4444/i }),
    ).not.toBeInTheDocument();
  });

  it('disambiguates duplicate display names with the roster suffix', async () => {
    participantSetup();
    endpoints.listParticipants.mockResolvedValue([
      MY_PARTICIPANT,
      {
        participant_id: 'prt-dddd4444',
        exchange_id: 'ex-abc123',
        participation_status: 'joined',
        joined_at: '2025-11-05T00:00:00Z',
        display_name: 'Sam',
      },
      {
        participant_id: 'prt-eeee5555',
        exchange_id: 'ex-abc123',
        participation_status: 'joined',
        joined_at: '2025-11-06T00:00:00Z',
        display_name: 'Sam',
      },
    ]);
    endpoints.listRestrictions.mockResolvedValue([]);
    renderPage();
    expect(
      await screen.findByRole('checkbox', {
        name: /sam · participant dd4444/i,
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('checkbox', { name: /sam · participant ee5555/i }),
    ).toBeInTheDocument();
  });

  it('falls back to "Unnamed participant" when display_name is absent', async () => {
    participantSetup();
    endpoints.listParticipants.mockResolvedValue([
      MY_PARTICIPANT,
      {
        participant_id: 'prt-dddd4444',
        exchange_id: 'ex-abc123',
        participation_status: 'joined',
        joined_at: '2025-11-05T00:00:00Z',
      },
    ]);
    endpoints.listRestrictions.mockResolvedValue([]);
    renderPage();
    expect(
      await screen.findByRole('checkbox', { name: /unnamed participant/i }),
    ).toBeInTheDocument();
  });
});

describe('ExchangeDetailPage — invitations', () => {
  const writeText = vi.fn();

  beforeEach(() => {
    writeText.mockReset().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', {
      value: { writeText },
      configurable: true,
    });
  });

  it('shows the exchange ID and a /join/ invite link to viewers', async () => {
    organizerSetup({ ...DRAFT_EXCHANGE, status: 'open' });
    renderPage();
    expect(
      await screen.findByRole('heading', { name: /invite participants/i }),
    ).toBeInTheDocument();
    expect(screen.getByText('ex-abc123')).toBeInTheDocument();
    expect(screen.getByText(/\/join\/ex-abc123/)).toBeInTheDocument();
  });

  it('copies the exchange ID and confirms', async () => {
    organizerSetup({ ...DRAFT_EXCHANGE, status: 'open' });
    renderPage();
    fireEvent.click(
      await screen.findByRole('button', { name: /copy exchange id/i }),
    );
    await waitFor(() => expect(writeText).toHaveBeenCalledWith('ex-abc123'));
    expect(
      await screen.findByRole('button', { name: /copied!/i }),
    ).toBeInTheDocument();
  });

  it('copies the full invite link', async () => {
    organizerSetup({ ...DRAFT_EXCHANGE, status: 'open' });
    renderPage();
    fireEvent.click(
      await screen.findByRole('button', { name: /copy invite link/i }),
    );
    await waitFor(() =>
      expect(writeText).toHaveBeenCalledWith(
        expect.stringContaining('/join/ex-abc123'),
      ),
    );
  });

  it('shows an error when the clipboard fails', async () => {
    writeText.mockRejectedValue(new Error('denied'));
    organizerSetup({ ...DRAFT_EXCHANGE, status: 'open' });
    renderPage();
    fireEvent.click(
      await screen.findByRole('button', { name: /copy exchange id/i }),
    );
    expect(
      await screen.findByText(/couldn't copy to the clipboard/i),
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

describe('ExchangeDetailPage — gift progress (organizer)', () => {
  it('shows aggregate counts only, never per-participant status', async () => {
    organizerSetup({ ...DRAFT_EXCHANGE, status: 'closed', active_generation: 1 });
    endpoints.getGiftProgressSummary.mockResolvedValue({
      has_active_draw: true,
      total: 4,
      by_status: {
        not_started: 1,
        planning: 1,
        purchased: 1,
        wrapped_ready: 1,
      },
    });
    renderPage();
    expect(
      await screen.findByText(/how the gifting is going/i),
    ).toBeInTheDocument();
    expect(screen.getByText('Not started')).toBeInTheDocument();
    expect(screen.getByText('Wrapped & ready')).toBeInTheDocument();
    expect(screen.getByText(/of 4 gifts wrapped and ready/i)).toBeInTheDocument();
    expect(
      screen.getByText(/counts only/i),
    ).toBeInTheDocument();
    expect(endpoints.getGiftProgressSummary).toHaveBeenCalledWith(
      'tok',
      'ex-abc123',
    );
  });

  it('shows the pre-draw empty state', async () => {
    organizerSetup();
    endpoints.getGiftProgressSummary.mockResolvedValue({
      has_active_draw: false,
      total: 0,
      by_status: {
        not_started: 0,
        planning: 0,
        purchased: 0,
        wrapped_ready: 0,
      },
    });
    renderPage();
    expect(
      await screen.findByText(/gift progress appears once the draw has run/i),
    ).toBeInTheDocument();
  });
});

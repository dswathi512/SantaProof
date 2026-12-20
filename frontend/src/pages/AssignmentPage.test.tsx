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
  getMyAssignment: vi.fn(),
  getAssignedWishlist: vi.fn(),
  getMyGiftProgress: vi.fn(),
  putMyGiftProgress: vi.fn(),
  requestDropout: vi.fn(),
}));

vi.mock('../auth/cognito', () => cognito);
vi.mock('../api/endpoints', () => endpoints);

import { AuthProvider } from '../auth';
import { ApiError } from '../api/client';
import AssignmentPage from './AssignmentPage';
import type {
  DropoutOutcome,
  Exchange,
  MyAssignment,
  Wishlist,
} from '../types';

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

const OPEN_EXCHANGE: Exchange = { ...CLOSED_EXCHANGE, status: 'open', active_generation: null };

const ASSIGNMENT: MyAssignment = {
  exchange_id: 'ex-abc123',
  generation: 1,
  recipient_participant_id: 'prt-recipient99',
};

const RECIPIENT_WISHLIST: Wishlist = {
  wishlist_id: 'wl-9',
  participant_id: 'prt-recipient99',
  updated_at: '2025-11-10T00:00:00Z',
  items: [
    {
      item_id: 'itm-r1',
      title: 'Board game',
      description: 'Strategy type',
      category: 'Games',
      url: null,
      estimated_price: 30,
    },
  ],
};

const RECOVERY_SUCCESS: DropoutOutcome = {
  status: 'success',
  generation: 2,
};

function renderPage() {
  return render(
    <AuthProvider>
      <MemoryRouter initialEntries={['/app/exchanges/ex-abc123/reveal']}>
        <Routes>
          <Route
            path="/app/exchanges/:exchangeId/reveal"
            element={<AssignmentPage />}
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

beforeEach(() => {
  vi.clearAllMocks();
  cognito.getAuthUser.mockResolvedValue(authedUser);
  cognito.getAccessToken.mockResolvedValue('tok');
  endpoints.getMe.mockResolvedValue(profile);
  endpoints.getMyGiftProgress.mockResolvedValue(null);
  endpoints.putMyGiftProgress.mockImplementation(
    async (_t: string, _e: string, input: { status: string }) => ({
      exchange_id: 'ex-abc123',
      giver_id: 'prt-me',
      status: input.status,
      transferability: null,
      category: null,
      compatible_categories: null,
      personalized: null,
    }),
  );
});

describe('AssignmentPage', () => {
  it('shows the not-drawn state while the exchange is open', async () => {
    endpoints.getExchange.mockResolvedValue(OPEN_EXCHANGE);
    endpoints.getMyAssignment.mockResolvedValue(null);
    renderPage();
    expect(
      await screen.findByText(/draw hasn.t happened yet/i),
    ).toBeInTheDocument();
  });

  it('shows the unavailable state when no assignment exists after draw', async () => {
    endpoints.getExchange.mockResolvedValue(CLOSED_EXCHANGE);
    endpoints.getMyAssignment.mockResolvedValue(null);
    renderPage();
    expect(
      await screen.findByText(/no assignment to reveal/i),
    ).toBeInTheDocument();
  });

  it('shows a calm state on assignments_unavailable (inconsistent generation)', async () => {
    endpoints.getExchange.mockResolvedValue(CLOSED_EXCHANGE);
    endpoints.getMyAssignment.mockRejectedValue(
      new ApiError(409, 'assignments_unavailable'),
    );
    renderPage();
    expect(
      await screen.findByText(/no assignment to reveal/i),
    ).toBeInTheDocument();
  });

  it('reveals the recipient and fetches only the authorized wishlist', async () => {
    endpoints.getExchange.mockResolvedValue(CLOSED_EXCHANGE);
    endpoints.getMyAssignment.mockResolvedValue(ASSIGNMENT);
    endpoints.getAssignedWishlist.mockResolvedValue(RECIPIENT_WISHLIST);
    renderPage();

    expect(
      await screen.findByText(/your christmas surprise is ready/i),
    ).toBeInTheDocument();
    // Recipient is anonymized — participant id suffix only.
    expect(screen.queryByText(/recipient99/i)).not.toBeInTheDocument();

    fireEvent.click(
      screen.getByRole('button', { name: /reveal my recipient/i }),
    );

    expect(
      await screen.findByText(/you've got someone special/i),
    ).toBeInTheDocument();
    expect(
      screen.getAllByText(/Participant ••NT99/).length,
    ).toBeGreaterThan(0);
    // Assigned wishlist fetched via the authorized endpoint only.
    await waitFor(() =>
      expect(endpoints.getAssignedWishlist).toHaveBeenCalledWith(
        'tok',
        'ex-abc123',
      ),
    );
    expect(await screen.findByText('Board game')).toBeInTheDocument();
    // Privacy copy present.
    expect(screen.getByText(/private to you/i)).toBeInTheDocument();
  });

  it('re-fetches the assignment on revisit (no client-side storage)', async () => {
    endpoints.getExchange.mockResolvedValue(CLOSED_EXCHANGE);
    endpoints.getMyAssignment.mockResolvedValue(ASSIGNMENT);
    endpoints.getAssignedWishlist.mockResolvedValue(null);
    const { unmount } = renderPage();
    await screen.findByText(/your christmas surprise is ready/i);
    unmount();
    renderPage();
    await screen.findByText(/your christmas surprise is ready/i);
    expect(endpoints.getMyAssignment).toHaveBeenCalledTimes(2);
    expect(endpoints.getMyAssignment).toHaveBeenLastCalledWith(
      'tok',
      'ex-abc123',
    );
  });

  it('handles a recipient with no wishlist', async () => {
    endpoints.getExchange.mockResolvedValue(CLOSED_EXCHANGE);
    endpoints.getMyAssignment.mockResolvedValue(ASSIGNMENT);
    endpoints.getAssignedWishlist.mockResolvedValue(null);
    renderPage();
    fireEvent.click(
      await screen.findByRole('button', { name: /reveal my recipient/i }),
    );
    expect(
      await screen.findByText(/haven't shared a wishlist yet/i),
    ).toBeInTheDocument();
  });

  it('shows not-found on 404', async () => {
    endpoints.getExchange.mockRejectedValue(new ApiError(404, 'exchange_not_found'));
    endpoints.getMyAssignment.mockResolvedValue(null);
    renderPage();
    expect(
      await screen.findByText(/isn't available/i),
    ).toBeInTheDocument();
  });

  it('shows the persisted gift status and saves an update', async () => {
    endpoints.getExchange.mockResolvedValue(CLOSED_EXCHANGE);
    endpoints.getMyAssignment.mockResolvedValue(ASSIGNMENT);
    endpoints.getMyGiftProgress.mockResolvedValue({
      exchange_id: 'ex-abc123',
      giver_id: 'prt-me',
      status: 'planning',
      transferability: null,
      category: null,
      compatible_categories: null,
      personalized: null,
    });
    renderPage();

    expect(await screen.findByText(/your gift progress/i)).toBeInTheDocument();
    expect(screen.getAllByText('Planning').length).toBeGreaterThan(0);
    expect(endpoints.getMyGiftProgress).toHaveBeenCalledWith('tok', 'ex-abc123');

    const select = screen.getByLabelText(/update status/i);
    fireEvent.change(select, { target: { value: 'purchased' } });
    fireEvent.click(screen.getByRole('button', { name: /save progress/i }));

    await waitFor(() =>
      expect(endpoints.putMyGiftProgress).toHaveBeenCalledWith('tok', 'ex-abc123', {
        status: 'purchased',
      }),
    );
    expect(await screen.findByText(/saved/i)).toBeInTheDocument();
  });

  it('shows a save error when the backend rejects the update', async () => {
    endpoints.getExchange.mockResolvedValue(CLOSED_EXCHANGE);
    endpoints.getMyAssignment.mockResolvedValue(ASSIGNMENT);
    endpoints.putMyGiftProgress.mockRejectedValue(
      new ApiError(500, 'internal_error'),
    );
    renderPage();

    await screen.findByText(/your gift progress/i);
    fireEvent.change(screen.getByLabelText(/update status/i), {
      target: { value: 'planning' },
    });
    fireEvent.click(screen.getByRole('button', { name: /save progress/i }));
    expect(
      await screen.findByText(/couldn't save your gift status/i),
    ).toBeInTheDocument();
  });

  it('shows the Drop out action once the draw has run', async () => {
    endpoints.getExchange.mockResolvedValue(CLOSED_EXCHANGE);
    endpoints.getMyAssignment.mockResolvedValue(ASSIGNMENT);
    endpoints.getAssignedWishlist.mockResolvedValue(null);
    renderPage();
    expect(
      await screen.findByRole('button', { name: /drop out/i }),
    ).toBeInTheDocument();
  });

  it('hides Drop out while the exchange is still open', async () => {
    endpoints.getExchange.mockResolvedValue(OPEN_EXCHANGE);
    endpoints.getMyAssignment.mockResolvedValue(null);
    renderPage();
    await screen.findByText(/the draw hasn.t happened yet/i);
    expect(
      screen.queryByRole('button', { name: /drop out/i }),
    ).not.toBeInTheDocument();
  });

  it('cancel closes the confirmation without any API request', async () => {
    endpoints.getExchange.mockResolvedValue(CLOSED_EXCHANGE);
    endpoints.getMyAssignment.mockResolvedValue(ASSIGNMENT);
    endpoints.getAssignedWishlist.mockResolvedValue(null);
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: /drop out/i }));
    expect(
      screen.getByText(/are you sure you want to drop out/i),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /^cancel$/i }));
    expect(
      screen.queryByText(/are you sure you want to drop out/i),
    ).not.toBeInTheDocument();
    expect(endpoints.requestDropout).not.toHaveBeenCalled();
  });

  it('confirm calls the existing dropout endpoint once', async () => {
    endpoints.getExchange.mockResolvedValue(CLOSED_EXCHANGE);
    endpoints.getMyAssignment.mockResolvedValue(ASSIGNMENT);
    endpoints.getAssignedWishlist.mockResolvedValue(null);
    endpoints.requestDropout.mockResolvedValue(RECOVERY_SUCCESS);
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: /drop out/i }));
    const confirm = await screen.findByRole('button', {
      name: /confirm dropout/i,
    });
    // Duplicate submissions while busy are ignored.
    fireEvent.click(confirm);
    fireEvent.click(confirm);
    await waitFor(() =>
      expect(endpoints.requestDropout).toHaveBeenCalledTimes(1),
    );
    expect(endpoints.requestDropout).toHaveBeenCalledWith('tok', 'ex-abc123');
  });

  it('shows the automatic-recovery outcome and hides gift progress', async () => {
    endpoints.getExchange.mockResolvedValue(CLOSED_EXCHANGE);
    endpoints.getMyAssignment.mockResolvedValue(ASSIGNMENT);
    endpoints.getAssignedWishlist.mockResolvedValue(null);
    endpoints.requestDropout.mockResolvedValue(RECOVERY_SUCCESS);
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: /drop out/i }));
    fireEvent.click(
      await screen.findByRole('button', { name: /confirm dropout/i }),
    );
    expect(
      await screen.findByText(/activated automatically/i),
    ).toBeInTheDocument();
    // After dropout the participant is no longer active: no Drop out
    // button and no gift-progress editing.
    expect(
      screen.queryByRole('button', { name: /drop out/i }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByText(/your gift progress/i),
    ).not.toBeInTheDocument();
  });

  it('shows the organizer-approval outcome without proposal details', async () => {
    endpoints.getExchange.mockResolvedValue(CLOSED_EXCHANGE);
    endpoints.getMyAssignment.mockResolvedValue(ASSIGNMENT);
    endpoints.getAssignedWishlist.mockResolvedValue(null);
    endpoints.requestDropout.mockResolvedValue({
      ...RECOVERY_SUCCESS,
      status: 'requires_approval',
      requires_organizer_approval: true,
    });
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: /drop out/i }));
    fireEvent.click(
      await screen.findByRole('button', { name: /confirm dropout/i }),
    );
    expect(
      await screen.findByText(/waiting for organizer approval/i),
    ).toBeInTheDocument();
    // No proposal internals are rendered for participants.
    expect(screen.queryByText(/proposal/i)).not.toBeInTheDocument();
  });

  it('shows the preserved-draw outcome when planning fails', async () => {
    endpoints.getExchange.mockResolvedValue(CLOSED_EXCHANGE);
    endpoints.getMyAssignment.mockResolvedValue(ASSIGNMENT);
    endpoints.getAssignedWishlist.mockResolvedValue(null);
    endpoints.requestDropout.mockResolvedValue({
      ...RECOVERY_SUCCESS,
      status: 'no_valid_plan',
    });
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: /drop out/i }));
    fireEvent.click(
      await screen.findByRole('button', { name: /confirm dropout/i }),
    );
    expect(
      await screen.findByText(/existing draw has been preserved/i),
    ).toBeInTheDocument();
  });

  it('surfaces backend dropout errors without losing state', async () => {
    endpoints.getExchange.mockResolvedValue(CLOSED_EXCHANGE);
    endpoints.getMyAssignment.mockResolvedValue(ASSIGNMENT);
    endpoints.getAssignedWishlist.mockResolvedValue(null);
    endpoints.requestDropout.mockRejectedValue(
      new ApiError(409, 'invalid_participant_transition'),
    );
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: /drop out/i }));
    fireEvent.click(
      await screen.findByRole('button', { name: /confirm dropout/i }),
    );
    expect(
      await screen.findByText(/already dropped out/i),
    ).toBeInTheDocument();
    // Still on the assignment page — the reveal content remains.
    expect(
      screen.getByRole('button', { name: /reveal my recipient/i }),
    ).toBeInTheDocument();
  });
});

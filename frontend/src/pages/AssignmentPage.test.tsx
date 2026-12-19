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
}));

vi.mock('../auth/cognito', () => cognito);
vi.mock('../api/endpoints', () => endpoints);

import { AuthProvider } from '../auth';
import { ApiError } from '../api/client';
import AssignmentPage from './AssignmentPage';
import type { Exchange, MyAssignment, Wishlist } from '../types';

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
});

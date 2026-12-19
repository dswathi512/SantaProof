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
  getMyWishlist: vi.fn(),
  putMyWishlist: vi.fn(),
  deleteMyWishlist: vi.fn(),
}));

vi.mock('../auth/cognito', () => cognito);
vi.mock('../api/endpoints', () => endpoints);

import { AuthProvider } from '../auth';
import { ApiError } from '../api/client';
import WishlistPage from './WishlistPage';
import type { Exchange, Wishlist } from '../types';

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
  organizer_mode: 'organizer_only',
  active_generation: null,
};

const WISHLIST: Wishlist = {
  wishlist_id: 'wl-1',
  participant_id: 'prt-1',
  updated_at: '2025-11-10T00:00:00Z',
  items: [
    {
      item_id: 'itm-1',
      title: 'Noise-cancelling headphones',
      description: 'Any colour',
      category: 'Tech',
      url: 'https://example.com/headphones',
      estimated_price: 40,
    },
    {
      item_id: 'itm-2',
      title: 'Fair-trade hot chocolate',
      description: null,
      category: 'Food',
      url: null,
      estimated_price: null,
    },
  ],
};

function renderPage() {
  return render(
    <AuthProvider>
      <MemoryRouter initialEntries={['/app/exchanges/ex-abc123/wishlist']}>
        <Routes>
          <Route
            path="/app/exchanges/:exchangeId/wishlist"
            element={<WishlistPage />}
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
  endpoints.getExchange.mockResolvedValue(OPEN_EXCHANGE);
});

describe('WishlistPage', () => {
  it('loads and renders wishlist items', async () => {
    endpoints.getMyWishlist.mockResolvedValue(WISHLIST);
    renderPage();
    expect(
      await screen.findByText('Noise-cancelling headphones'),
    ).toBeInTheDocument();
    expect(screen.getByText('Fair-trade hot chocolate')).toBeInTheDocument();
    expect(screen.getByText('Tech')).toBeInTheDocument();
    expect(endpoints.getMyWishlist).toHaveBeenCalledWith('tok', 'ex-abc123');
  });

  it('shows the empty state when no wishlist exists', async () => {
    endpoints.getMyWishlist.mockResolvedValue(null);
    renderPage();
    expect(
      await screen.findByText('Your wishlist is empty.'),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: /add your first item/i }),
    ).toBeInTheDocument();
  });

  it('adds an item via whole-list PUT with a generated item_id', async () => {
    endpoints.getMyWishlist.mockResolvedValue(null);
    endpoints.putMyWishlist.mockImplementation((_t, _e, items) =>
      Promise.resolve({ ...WISHLIST, items }),
    );
    renderPage();
    fireEvent.click(
      await screen.findByRole('button', { name: /add your first item/i }),
    );
    fireEvent.change(screen.getByLabelText(/item title/i), {
      target: { value: 'Board game' },
    });
    fireEvent.click(screen.getByRole('button', { name: /^add item$/i }));
    await waitFor(() => expect(endpoints.putMyWishlist).toHaveBeenCalled());
    const items = endpoints.putMyWishlist.mock.calls[0][2];
    expect(items).toHaveLength(1);
    expect(items[0].title).toBe('Board game');
    expect(items[0].item_id).toMatch(/^itm-/);
    expect(await screen.findByText('Board game')).toBeInTheDocument();
  });

  it('edits an existing item preserving its item_id', async () => {
    endpoints.getMyWishlist.mockResolvedValue(WISHLIST);
    endpoints.putMyWishlist.mockImplementation((_t, _e, items) =>
      Promise.resolve({ ...WISHLIST, items }),
    );
    renderPage();
    await screen.findByText('Noise-cancelling headphones');
    fireEvent.click(screen.getAllByRole('button', { name: /^edit$/i })[0]);
    const titleInput = screen.getByLabelText(/item title/i);
    fireEvent.change(titleInput, { target: { value: 'Wireless earbuds' } });
    fireEvent.click(screen.getByRole('button', { name: /save changes/i }));
    await waitFor(() => expect(endpoints.putMyWishlist).toHaveBeenCalled());
    const items = endpoints.putMyWishlist.mock.calls[0][2];
    expect(items[0].item_id).toBe('itm-1');
    expect(items[0].title).toBe('Wireless earbuds');
    // Untouched item is carried through unchanged.
    expect(items[1].item_id).toBe('itm-2');
  });

  it('deletes an item via PUT without it', async () => {
    endpoints.getMyWishlist.mockResolvedValue(WISHLIST);
    endpoints.putMyWishlist.mockImplementation((_t, _e, items) =>
      Promise.resolve({ ...WISHLIST, items }),
    );
    renderPage();
    await screen.findByText('Noise-cancelling headphones');
    fireEvent.click(screen.getAllByRole('button', { name: /^remove$/i })[0]);
    await waitFor(() => expect(endpoints.putMyWishlist).toHaveBeenCalled());
    const items = endpoints.putMyWishlist.mock.calls[0][2];
    expect(items).toHaveLength(1);
    expect(items[0].item_id).toBe('itm-2');
  });

  it('clears the whole wishlist via DELETE', async () => {
    endpoints.getMyWishlist.mockResolvedValue(WISHLIST);
    endpoints.deleteMyWishlist.mockResolvedValue(undefined);
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    renderPage();
    await screen.findByText('Noise-cancelling headphones');
    fireEvent.click(screen.getByRole('button', { name: /clear wishlist/i }));
    await waitFor(() =>
      expect(endpoints.deleteMyWishlist).toHaveBeenCalledWith('tok', 'ex-abc123'),
    );
    expect(
      await screen.findByText('Your wishlist is empty.'),
    ).toBeInTheDocument();
  });

  it('validates item fields before saving', async () => {
    endpoints.getMyWishlist.mockResolvedValue(null);
    renderPage();
    fireEvent.click(
      await screen.findByRole('button', { name: /add your first item/i }),
    );
    fireEvent.click(screen.getByRole('button', { name: /^add item$/i }));
    expect(await screen.findByText(/item title is required/i)).toBeInTheDocument();
    expect(endpoints.putMyWishlist).not.toHaveBeenCalled();
  });

  it('shows a participant-only state on 403 (organizer-only)', async () => {
    endpoints.getMyWishlist.mockRejectedValue(new ApiError(403, 'unauthorized'));
    renderPage();
    expect(
      await screen.findByText('Wishlists are for participants.'),
    ).toBeInTheDocument();
  });

  it('shows read-only mode once the exchange is closed', async () => {
    endpoints.getExchange.mockResolvedValue({
      ...OPEN_EXCHANGE,
      status: 'closed',
      active_generation: 1,
    });
    endpoints.getMyWishlist.mockResolvedValue(WISHLIST);
    renderPage();
    await screen.findByText('Noise-cancelling headphones');
    expect(screen.getByText(/read-only now/i)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^edit$/i })).not.toBeInTheDocument();
    expect(endpoints.putMyWishlist).not.toHaveBeenCalled();
  });
});

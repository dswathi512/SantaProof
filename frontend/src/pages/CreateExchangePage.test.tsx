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
  createExchange: vi.fn(),
}));

vi.mock('../auth/cognito', () => cognito);
vi.mock('../api/endpoints', () => endpoints);

import { AuthProvider } from '../auth';
import CreateExchangePage from './CreateExchangePage';

const authedUser = { username: 'a@b.c', userId: 'sub-1' };
const profile = {
  user_id: 'usr-1',
  email: 'a@b.c',
  display_name: 'Alice',
  created_at: '2025-01-01T00:00:00Z',
  email_verified: false,
};

function renderPage() {
  return render(
    <AuthProvider>
      <MemoryRouter initialEntries={['/app/exchanges/new']}>
        <Routes>
          <Route path="/app/exchanges/new" element={<CreateExchangePage />} />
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

async function fillValidForm() {
  fireEvent.change(await screen.findByLabelText(/exchange name/i), {
    target: { value: 'Family Christmas' },
  });
  fireEvent.change(screen.getByLabelText(/^budget/i), {
    target: { value: '50' },
  });
  fireEvent.change(screen.getByLabelText(/currency/i), {
    target: { value: 'USD' },
  });
  fireEvent.change(screen.getByLabelText(/exchange date/i), {
    target: { value: '2025-12-25' },
  });
}

beforeEach(() => {
  vi.clearAllMocks();
  cognito.getAuthUser.mockResolvedValue(authedUser);
  cognito.getAccessToken.mockResolvedValue('tok');
  endpoints.getMe.mockResolvedValue(profile);
});

describe('CreateExchangePage', () => {
  it('shows both organizer participation modes', async () => {
    renderPage();
    expect(await screen.findByText('Organize only')).toBeInTheDocument();
    expect(screen.getByText('Organize & participate')).toBeInTheDocument();
    expect(
      screen.getByText(/never see the complete assignment mapping/i),
    ).toBeInTheDocument();
  });

  it('validates required fields before submitting', async () => {
    renderPage();
    await screen.findByText('Organize only');
    fireEvent.click(screen.getByRole('button', { name: /create exchange/i }));
    expect(await screen.findByText(/exchange name is required/i)).toBeInTheDocument();
    expect(screen.getByText(/budget greater than zero/i)).toBeInTheDocument();
    expect(screen.getByText(/pick an exchange date/i)).toBeInTheDocument();
    expect(endpoints.createExchange).not.toHaveBeenCalled();
  });

  it('creates with organizer_only by default and navigates to detail', async () => {
    endpoints.createExchange.mockResolvedValue({
      exchange_id: 'ex-new1',
      name: 'Family Christmas',
      budget_amount: 50,
      currency: 'USD',
      exchange_date: '2025-12-25',
      status: 'draft',
      created_at: '2025-11-01T00:00:00Z',
      organizer_mode: 'organizer_only',
      active_generation: null,
    });
    renderPage();
    await fillValidForm();
    fireEvent.click(screen.getByRole('button', { name: /create exchange/i }));
    await waitFor(() =>
      expect(endpoints.createExchange).toHaveBeenCalledWith('tok', {
        name: 'Family Christmas',
        budget_amount: 50,
        currency: 'USD',
        exchange_date: '2025-12-25',
        organizer_mode: 'organizer_only',
      }),
    );
    expect(await screen.findByText('EXCHANGE DETAIL PAGE')).toBeInTheDocument();
  });

  it('sends organizer_and_participant when that mode is selected', async () => {
    endpoints.createExchange.mockResolvedValue({
      exchange_id: 'ex-new2',
      name: 'Family Christmas',
      budget_amount: 50,
      currency: 'USD',
      exchange_date: '2025-12-25',
      status: 'draft',
      created_at: '2025-11-01T00:00:00Z',
      organizer_mode: 'organizer_and_participant',
      active_generation: null,
    });
    renderPage();
    await fillValidForm();
    fireEvent.click(screen.getByLabelText(/organize & participate/i));
    fireEvent.click(screen.getByRole('button', { name: /create exchange/i }));
    await waitFor(() =>
      expect(endpoints.createExchange).toHaveBeenCalledWith(
        'tok',
        expect.objectContaining({
          organizer_mode: 'organizer_and_participant',
        }),
      ),
    );
  });
});

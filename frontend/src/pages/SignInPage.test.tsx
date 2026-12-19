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
}));

vi.mock('../auth/cognito', () => cognito);
vi.mock('../api/endpoints', () => endpoints);

import { AuthProvider } from '../auth';
import SignInPage from './SignInPage';

function renderPage(ui: ReactNode, route = '/sign-in') {
  return render(
    <AuthProvider>
      <MemoryRouter initialEntries={[route]}>
        <Routes>
          <Route path="/sign-in" element={ui} />
          <Route path="/app" element={<div>APP DESTINATION</div>} />
          <Route path="/sign-up" element={<div>SIGN UP PAGE</div>} />
        </Routes>
      </MemoryRouter>
    </AuthProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.stubEnv('VITE_AWS_REGION', 'us-east-1');
  vi.stubEnv('VITE_COGNITO_USER_POOL_ID', 'us-east-1_Test');
  vi.stubEnv('VITE_COGNITO_CLIENT_ID', 'client-123');
  vi.stubEnv('VITE_API_BASE_URL', 'https://api.example.com');
  cognito.getAuthUser.mockResolvedValue(null);
});

describe('SignInPage', () => {
  it('shows the config notice when env is missing — no fake auth', () => {
    vi.stubEnv('VITE_COGNITO_CLIENT_ID', '');
    renderPage(<SignInPage />);
    expect(screen.getByText(/configuration needed/i)).toBeInTheDocument();
    expect(screen.queryByLabelText(/password/i)).not.toBeInTheDocument();
  });

  it('validates required fields before calling Cognito', async () => {
    renderPage(<SignInPage />);
    fireEvent.click(screen.getByRole('button', { name: 'Sign In' }));
    expect(await screen.findByText('Enter a valid email address.')).toBeInTheDocument();
    expect(screen.getByText('Enter your password.')).toBeInTheDocument();
    expect(cognito.signInUser).not.toHaveBeenCalled();
  });

  it('signs in and navigates to the return destination', async () => {
    cognito.signInUser.mockResolvedValue({ isSignedIn: true, nextStep: 'DONE' });
    cognito.getAuthUser
      .mockResolvedValueOnce(null)
      .mockResolvedValue({ username: 'a@b.c', userId: 'sub-1' });
    cognito.getAccessToken.mockResolvedValue('tok');
    endpoints.getMe.mockResolvedValue({
      user_id: 'usr-1',
      email: 'a@b.c',
      display_name: 'Alice',
      created_at: '2025-01-01T00:00:00Z',
      email_verified: false,
    });
    renderPage(<SignInPage />, '/sign-in?next=/app');
    fireEvent.change(screen.getByLabelText('Email'), {
      target: { value: 'a@b.c' },
    });
    fireEvent.change(screen.getByLabelText('Password'), {
      target: { value: 'secret-pw' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Sign In' }));
    expect(await screen.findByText('APP DESTINATION')).toBeInTheDocument();
    expect(cognito.signInUser).toHaveBeenCalledWith('a@b.c', 'secret-pw');
  });

  it('shows a friendly message on bad credentials', async () => {
    const err = new Error('bad');
    err.name = 'NotAuthorizedException';
    cognito.signInUser.mockRejectedValue(err);
    renderPage(<SignInPage />);
    fireEvent.change(screen.getByLabelText('Email'), {
      target: { value: 'a@b.c' },
    });
    fireEvent.change(screen.getByLabelText('Password'), {
      target: { value: 'wrong' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Sign In' }));
    expect(
      await screen.findByText('Incorrect email or password.'),
    ).toBeInTheDocument();
  });

  it('requests a password reset code', async () => {
    cognito.requestPasswordReset.mockResolvedValue(undefined);
    renderPage(<SignInPage />);
    fireEvent.click(screen.getByText('Forgot password?'));
    fireEvent.change(screen.getByLabelText('Email'), {
      target: { value: 'a@b.c' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Send reset code' }));
    await waitFor(() =>
      expect(cognito.requestPasswordReset).toHaveBeenCalledWith('a@b.c'),
    );
    expect(
      await screen.findByLabelText('Verification code'),
    ).toBeInTheDocument();
  });
});

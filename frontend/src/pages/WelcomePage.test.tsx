import { fireEvent, render, screen } from '@testing-library/react';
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
import { ApiError } from '../api/client';
import WelcomePage from './WelcomePage';

function renderPage(ui: ReactNode) {
  return render(
    <AuthProvider>
      <MemoryRouter initialEntries={['/welcome']}>
        <Routes>
          <Route path="/welcome" element={ui} />
          <Route path="/app" element={<div>APP DESTINATION</div>} />
        </Routes>
      </MemoryRouter>
    </AuthProvider>,
  );
}

const authedUser = { username: 'a@b.c', userId: 'sub-1' };
const profile = {
  user_id: 'usr-1',
  email: 'a@b.c',
  display_name: 'Alice',
  created_at: '2025-01-01T00:00:00Z',
  email_verified: false,
};

beforeEach(() => {
  vi.clearAllMocks();
  vi.stubEnv('VITE_AWS_REGION', 'us-east-1');
  vi.stubEnv('VITE_COGNITO_USER_POOL_ID', 'us-east-1_Test');
  vi.stubEnv('VITE_COGNITO_CLIENT_ID', 'client-123');
  vi.stubEnv('VITE_API_BASE_URL', 'https://api.example.com');
  cognito.getAuthUser.mockResolvedValue(authedUser);
  cognito.getAccessToken.mockResolvedValue('tok');
  endpoints.getMe.mockRejectedValue(new ApiError(401, 'unauthenticated'));
});

describe('WelcomePage', () => {
  it('validates display name and email before provisioning', async () => {
    renderPage(<WelcomePage />);
    fireEvent.click(screen.getByRole('button', { name: 'Continue' }));
    expect(
      await screen.findByText('Tell us what to call you.'),
    ).toBeInTheDocument();
    expect(endpoints.provisionUser).not.toHaveBeenCalled();
  });

  it('provisions the user and navigates to the app', async () => {
    endpoints.provisionUser.mockResolvedValue(profile);
    endpoints.getMe
      .mockRejectedValueOnce(new ApiError(401, 'unauthenticated')) // bootstrap
      .mockResolvedValueOnce(profile); // after provision
    renderPage(<WelcomePage />);
    fireEvent.change(screen.getByLabelText('Display name'), {
      target: { value: 'Alice' },
    });
    fireEvent.change(screen.getByLabelText('Email'), {
      target: { value: 'a@b.c' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Continue' }));
    expect(await screen.findByText('APP DESTINATION')).toBeInTheDocument();
    expect(endpoints.provisionUser).toHaveBeenCalledWith('tok', {
      email: 'a@b.c',
      display_name: 'Alice',
    });
  });
});

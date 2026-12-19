import { render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { ReactNode } from 'react';

/**
 * AuthContext tests — Cognito (auth/cognito) and the API endpoints are
 * mocked; fetch is not involved. These verify app auth STATE behaviour,
 * not real Cognito.
 */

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

vi.mock('./cognito', () => cognito);
vi.mock('../api/endpoints', () => endpoints);

import { AuthProvider, useAuth } from './index';
import { ApiError } from '../api/client';

function Probe() {
  const { status, profile, profileState, signOut, signIn } = useAuth();
  return (
    <div>
      <span data-testid="status">{status}</span>
      <span data-testid="profile-state">{profileState}</span>
      <span data-testid="profile">{profile?.display_name ?? 'none'}</span>
      <button onClick={() => void signOut()}>out</button>
      <button
        onClick={() =>
          void signIn('a@b.c', 'pw').then(() => undefined)
        }
      >
        in
      </button>
    </div>
  );
}

function renderAuth(children?: ReactNode) {
  return render(
    <AuthProvider>
      {children ?? <Probe />}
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
  vi.stubEnv('VITE_API_BASE_URL', 'https://api.example.com');
});

describe('AuthProvider bootstrap', () => {
  it('starts anonymous when no Cognito session exists', async () => {
    cognito.getAuthUser.mockResolvedValue(null);
    renderAuth();
    await waitFor(() =>
      expect(screen.getByTestId('status')).toHaveTextContent('anonymous'),
    );
    expect(cognito.getAccessToken).not.toHaveBeenCalled();
  });

  it('restores session and loads the profile on refresh', async () => {
    cognito.getAuthUser.mockResolvedValue(authedUser);
    cognito.getAccessToken.mockResolvedValue('tok');
    endpoints.getMe.mockResolvedValue(profile);
    renderAuth();
    await waitFor(() =>
      expect(screen.getByTestId('status')).toHaveTextContent('authenticated'),
    );
    await waitFor(() =>
      expect(screen.getByTestId('profile-state')).toHaveTextContent('ready'),
    );
    expect(screen.getByTestId('profile')).toHaveTextContent('Alice');
    expect(endpoints.getMe).toHaveBeenCalledWith('tok');
  });

  it('marks unprovisioned when the API returns 401', async () => {
    cognito.getAuthUser.mockResolvedValue(authedUser);
    cognito.getAccessToken.mockResolvedValue('tok');
    endpoints.getMe.mockRejectedValue(new ApiError(401, 'unauthenticated'));
    renderAuth();
    await waitFor(() =>
      expect(screen.getByTestId('profile-state')).toHaveTextContent(
        'unprovisioned',
      ),
    );
  });

  it('marks error on unexpected API failures', async () => {
    cognito.getAuthUser.mockResolvedValue(authedUser);
    cognito.getAccessToken.mockResolvedValue('tok');
    endpoints.getMe.mockRejectedValue(new ApiError(500, 'internal_error'));
    renderAuth();
    await waitFor(() =>
      expect(screen.getByTestId('profile-state')).toHaveTextContent('error'),
    );
  });
});

describe('signIn / signOut', () => {
  it('signIn authenticates and loads the profile', async () => {
    const { fireEvent } = await import('@testing-library/react');
    cognito.getAuthUser
      .mockResolvedValueOnce(null) // bootstrap: signed out
      .mockResolvedValueOnce(authedUser); // after signIn
    cognito.signInUser.mockResolvedValue({ isSignedIn: true, nextStep: 'DONE' });
    cognito.getAccessToken.mockResolvedValue('tok');
    endpoints.getMe.mockResolvedValue(profile);
    renderAuth();
    await waitFor(() =>
      expect(screen.getByTestId('status')).toHaveTextContent('anonymous'),
    );
    fireEvent.click(screen.getByText('in'));
    await waitFor(() =>
      expect(screen.getByTestId('profile-state')).toHaveTextContent('ready'),
    );
    expect(cognito.signInUser).toHaveBeenCalledWith('a@b.c', 'pw');
  });

  it('signOut clears session and profile', async () => {
    const { fireEvent } = await import('@testing-library/react');
    cognito.getAuthUser.mockResolvedValue(authedUser);
    cognito.getAccessToken.mockResolvedValue('tok');
    endpoints.getMe.mockResolvedValue(profile);
    cognito.signOutUser.mockResolvedValue(undefined);
    renderAuth();
    await waitFor(() =>
      expect(screen.getByTestId('profile-state')).toHaveTextContent('ready'),
    );
    fireEvent.click(screen.getByText('out'));
    await waitFor(() =>
      expect(screen.getByTestId('status')).toHaveTextContent('anonymous'),
    );
    expect(cognito.signOutUser).toHaveBeenCalled();
    expect(screen.getByTestId('profile')).toHaveTextContent('none');
  });
});

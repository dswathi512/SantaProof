import { beforeEach, describe, expect, it, vi } from 'vitest';

/**
 * Cognito wrapper tests — Amplify is fully mocked. These verify OUR
 * contract (which functions we call, which token we return), NOT real
 * Cognito behaviour. Real Cognito verification requires deployment.
 */

const amplifyAuth = vi.hoisted(() => ({
  signIn: vi.fn(),
  signUp: vi.fn(),
  confirmSignUp: vi.fn(),
  fetchAuthSession: vi.fn(),
  getCurrentUser: vi.fn(),
  signOut: vi.fn(),
  resetPassword: vi.fn(),
  confirmResetPassword: vi.fn(),
}));

vi.mock('aws-amplify', () => ({
  Amplify: { configure: vi.fn() },
}));

vi.mock('aws-amplify/auth', () => amplifyAuth);

import {
  getAccessToken,
  getAuthUser,
  signInUser,
  signUpUser,
} from './cognito';

beforeEach(() => {
  vi.clearAllMocks();
  vi.stubEnv('VITE_AWS_REGION', 'us-east-1');
  vi.stubEnv('VITE_COGNITO_USER_POOL_ID', 'us-east-1_Test');
  vi.stubEnv('VITE_COGNITO_CLIENT_ID', 'client-123');
  vi.stubEnv('VITE_API_BASE_URL', 'https://api.example.com');
});

describe('getAccessToken', () => {
  it('returns the ACCESS token string, never the ID token', async () => {
    amplifyAuth.fetchAuthSession.mockResolvedValue({
      tokens: {
        accessToken: { toString: () => 'ACCESS.jwt.here' },
        idToken: { toString: () => 'ID.jwt.here' },
      },
    });
    await expect(getAccessToken()).resolves.toBe('ACCESS.jwt.here');
  });

  it('returns null when signed out / no tokens', async () => {
    amplifyAuth.fetchAuthSession.mockResolvedValue({ tokens: undefined });
    await expect(getAccessToken()).resolves.toBeNull();
  });

  it('returns null when Amplify throws', async () => {
    amplifyAuth.fetchAuthSession.mockRejectedValue(new Error('no session'));
    await expect(getAccessToken()).resolves.toBeNull();
  });
});

describe('getAuthUser', () => {
  it('maps Cognito user to AuthUser', async () => {
    amplifyAuth.getCurrentUser.mockResolvedValue({
      username: 'a@b.c',
      userId: 'sub-1',
    });
    await expect(getAuthUser()).resolves.toEqual({
      username: 'a@b.c',
      userId: 'sub-1',
    });
  });

  it('returns null when signed out', async () => {
    amplifyAuth.getCurrentUser.mockRejectedValue(new Error('signed out'));
    await expect(getAuthUser()).resolves.toBeNull();
  });
});

describe('signInUser / signUpUser', () => {
  it('passes credentials through and maps the result', async () => {
    amplifyAuth.signIn.mockResolvedValue({
      isSignedIn: true,
      nextStep: { signInStep: 'DONE' },
    });
    await expect(signInUser('a@b.c', 'pw')).resolves.toEqual({
      isSignedIn: true,
      nextStep: 'DONE',
    });
    expect(amplifyAuth.signIn).toHaveBeenCalledWith({
      username: 'a@b.c',
      password: 'pw',
    });
  });

  it('signUp sends email as username and attribute', async () => {
    amplifyAuth.signUp.mockResolvedValue({
      isSignUpComplete: false,
      nextStep: { signUpStep: 'CONFIRM_SIGN_UP' },
    });
    await expect(signUpUser('a@b.c', 'password1')).resolves.toEqual({
      nextStep: 'CONFIRM_SIGN_UP',
      userConfirmed: false,
    });
    expect(amplifyAuth.signUp).toHaveBeenCalledWith({
      username: 'a@b.c',
      password: 'password1',
      options: { userAttributes: { email: 'a@b.c' } },
    });
  });

  it('propagates Amplify errors with their name intact', async () => {
    const err = new Error('bad');
    err.name = 'NotAuthorizedException';
    amplifyAuth.signIn.mockRejectedValue(err);
    await expect(signInUser('a@b.c', 'pw')).rejects.toMatchObject({
      name: 'NotAuthorizedException',
    });
  });
});

/**
 * Cognito authentication via AWS Amplify Auth (v6 modular API).
 *
 * Thin wrappers around `aws-amplify/auth` so the rest of the app never
 * touches Amplify types directly. Amplify is configured lazily on first
 * use and only when the required env config is present — importing this
 * module never throws in an unconfigured environment.
 *
 * Token persistence and silent refresh are handled by the Amplify SDK
 * (default secure storage); `getAccessToken` always returns a fresh,
 * auto-refreshed access token — never the ID token, which the backend
 * JWT authorizer rejects.
 */

import { Amplify } from 'aws-amplify';
import {
  confirmSignUp as amplifyConfirmSignUp,
  fetchAuthSession,
  getCurrentUser,
  resetPassword as amplifyResetPassword,
  confirmResetPassword as amplifyConfirmResetPassword,
  signIn as amplifySignIn,
  signOut as amplifySignOut,
  signUp as amplifySignUp,
} from 'aws-amplify/auth';
import type { FetchAuthSessionOptions } from 'aws-amplify/auth';

import { getConfig, isConfigured } from '../config';

let configured = false;

function ensureConfigured(): void {
  if (configured) return;
  const cfg = getConfig();
  if (!isConfigured(cfg)) {
    throw new Error(
      'SantaProof is not configured: set VITE_AWS_REGION, ' +
        'VITE_COGNITO_USER_POOL_ID, VITE_COGNITO_CLIENT_ID and ' +
        'VITE_API_BASE_URL.',
    );
  }
  Amplify.configure(
    {
      Auth: {
        Cognito: {
          userPoolId: cfg.userPoolId,
          userPoolClientId: cfg.userPoolClientId,
          loginWith: { email: true },
        },
      },
    },
    { ssr: false },
  );
  configured = true;
}

export class AuthNotConfiguredError extends Error {
  constructor() {
    super('authentication is not configured');
    this.name = 'AuthNotConfiguredError';
  }
}

export interface AuthUser {
  /** Cognito username (usually the email). */
  username: string;
  /** Cognito `sub` — the external identity the backend resolves. */
  userId: string;
}

export interface SignUpResult {
  /** e.g. 'CONFIRM_SIGN_UP' when a verification code is required. */
  nextStep: string;
  userConfirmed: boolean;
}

export interface SignInResult {
  isSignedIn: boolean;
  nextStep: string;
}

function friendlyAuthError(err: unknown): Error {
  // Amplify throws named exceptions; surface their `name` so callers
  // can map them without importing Amplify types.
  if (err instanceof Error) return err;
  return new Error(String(err));
}

/** Current signed-in Cognito user, or null when signed out. */
export async function getAuthUser(): Promise<AuthUser | null> {
  try {
    ensureConfigured();
  } catch {
    return null;
  }
  try {
    const user = await getCurrentUser();
    return { username: user.username, userId: user.userId };
  } catch {
    return null;
  }
}

/** Fresh access token for the Authorization header, or null. */
export async function getAccessToken(
  options?: FetchAuthSessionOptions,
): Promise<string | null> {
  try {
    ensureConfigured();
  } catch {
    return null;
  }
  try {
    const session = await fetchAuthSession(options);
    const token = session.tokens?.accessToken;
    return token ? token.toString() : null;
  } catch {
    return null;
  }
}

export async function signInUser(
  username: string,
  password: string,
): Promise<SignInResult> {
  ensureConfigured();
  try {
    const result = await amplifySignIn({ username, password });
    return {
      isSignedIn: result.isSignedIn,
      nextStep: result.nextStep.signInStep,
    };
  } catch (err) {
    throw friendlyAuthError(err);
  }
}

export async function signUpUser(
  email: string,
  password: string,
): Promise<SignUpResult> {
  ensureConfigured();
  try {
    const result = await amplifySignUp({
      username: email,
      password,
      options: { userAttributes: { email } },
    });
    return {
      nextStep: result.nextStep.signUpStep,
      userConfirmed: result.isSignUpComplete,
    };
  } catch (err) {
    throw friendlyAuthError(err);
  }
}

export async function confirmSignUpUser(
  username: string,
  confirmationCode: string,
): Promise<void> {
  ensureConfigured();
  try {
    await amplifyConfirmSignUp({ username, confirmationCode });
  } catch (err) {
    throw friendlyAuthError(err);
  }
}

export async function requestPasswordReset(username: string): Promise<void> {
  ensureConfigured();
  try {
    await amplifyResetPassword({ username });
  } catch (err) {
    throw friendlyAuthError(err);
  }
}

export async function confirmPasswordReset(
  username: string,
  confirmationCode: string,
  newPassword: string,
): Promise<void> {
  ensureConfigured();
  try {
    await amplifyConfirmResetPassword({
      username,
      confirmationCode,
      newPassword,
    });
  } catch (err) {
    throw friendlyAuthError(err);
  }
}

export async function signOutUser(): Promise<void> {
  ensureConfigured();
  try {
    await amplifySignOut();
  } catch (err) {
    throw friendlyAuthError(err);
  }
}

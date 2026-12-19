/**
 * Authentication state for the app.
 *
 * Two layers, kept distinct:
 * - Cognito session (Amplify): who is signed in, token lifecycle.
 * - SantaProof profile: the internal `User` resolved by the backend
 *   (`GET /users/me`). A verified Cognito subject with no identity
 *   link gets 401 -> `profileState === 'unprovisioned'` -> the app
 *   routes to the profile-completion screen.
 */

import {
  useCallback,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react';

import { ApiError } from '../api/client';
import { getMe } from '../api/endpoints';
import {
  confirmPasswordReset as cognitoConfirmPasswordReset,
  confirmSignUpUser as cognitoConfirmSignUp,
  getAccessToken,
  getAuthUser,
  requestPasswordReset as cognitoRequestPasswordReset,
  signInUser as cognitoSignIn,
  signOutUser as cognitoSignOut,
  signUpUser as cognitoSignUp,
} from './cognito';
import {
  AuthContext,
  type AuthContextValue,
  type AuthStatus,
  type ProfileState,
} from './session';
import type { User } from '../types';

async function loadProfile(): Promise<{
  profile: User | null;
  state: ProfileState;
}> {
  const token = await getAccessToken();
  if (!token) return { profile: null, state: 'unprovisioned' };
  try {
    const profile = await getMe(token);
    return { profile, state: 'ready' };
  } catch (err) {
    if (err instanceof ApiError && err.status === 401) {
      return { profile: null, state: 'unprovisioned' };
    }
    return { profile: null, state: 'error' };
  }
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<AuthStatus>('loading');
  const [user, setUser] = useState<AuthContextValue['user']>(null);
  const [profile, setProfile] = useState<User | null>(null);
  const [profileState, setProfileState] = useState<ProfileState>('unknown');

  const refreshProfile = useCallback(async () => {
    setProfileState('loading');
    const { profile: p, state } = await loadProfile();
    setProfile(p);
    setProfileState(state);
  }, []);

  // Bootstrap: restore the persisted Cognito session on load/refresh.
  useEffect(() => {
    let cancelled = false;
    (async () => {
      const authUser = await getAuthUser();
      if (cancelled) return;
      if (!authUser) {
        setStatus('anonymous');
        setProfileState('unknown');
        return;
      }
      setUser(authUser);
      setStatus('authenticated');
      const { profile: p, state } = await loadProfile();
      if (cancelled) return;
      setProfile(p);
      setProfileState(state);
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  const signIn = useCallback(
    async (email: string, password: string) => {
      const result = await cognitoSignIn(email, password);
      if (result.isSignedIn) {
        const authUser = await getAuthUser();
        setUser(authUser);
        setStatus('authenticated');
        await refreshProfile();
      }
      return result;
    },
    [refreshProfile],
  );

  const signUp = useCallback(
    (email: string, password: string) => cognitoSignUp(email, password),
    [],
  );

  const confirmSignUp = useCallback(
    (email: string, code: string) => cognitoConfirmSignUp(email, code),
    [],
  );

  const requestPasswordReset = useCallback(
    (email: string) => cognitoRequestPasswordReset(email),
    [],
  );

  const confirmPasswordReset = useCallback(
    (email: string, code: string, newPassword: string) =>
      cognitoConfirmPasswordReset(email, code, newPassword),
    [],
  );

  const signOut = useCallback(async () => {
    await cognitoSignOut();
    setUser(null);
    setProfile(null);
    setProfileState('unknown');
    setStatus('anonymous');
  }, []);

  const getToken = useCallback(() => getAccessToken(), []);

  const value = useMemo<AuthContextValue>(
    () => ({
      status,
      user,
      profile,
      profileState,
      signIn,
      signUp,
      confirmSignUp,
      requestPasswordReset,
      confirmPasswordReset,
      signOut,
      refreshProfile,
      getToken,
    }),
    [
      status,
      user,
      profile,
      profileState,
      signIn,
      signUp,
      confirmSignUp,
      requestPasswordReset,
      confirmPasswordReset,
      signOut,
      refreshProfile,
      getToken,
    ],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

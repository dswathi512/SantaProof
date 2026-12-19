/**
 * Auth context types and hook — kept separate from AuthContext.tsx so
 * the provider file exports only components (react-refresh friendly).
 */

import { createContext, useContext } from 'react';

import type { SignInResult, SignUpResult, AuthUser } from './cognito';
import type { User } from '../types';

export type AuthStatus = 'loading' | 'anonymous' | 'authenticated';
export type ProfileState =
  | 'unknown'
  | 'loading'
  | 'ready'
  | 'unprovisioned'
  | 'error';

export interface AuthContextValue {
  status: AuthStatus;
  /** Cognito user (username + sub), null when signed out. */
  user: AuthUser | null;
  /** Internal SantaProof profile once resolved. */
  profile: User | null;
  profileState: ProfileState;
  signIn: (email: string, password: string) => Promise<SignInResult>;
  signUp: (email: string, password: string) => Promise<SignUpResult>;
  confirmSignUp: (email: string, code: string) => Promise<void>;
  requestPasswordReset: (email: string) => Promise<void>;
  confirmPasswordReset: (
    email: string,
    code: string,
    newPassword: string,
  ) => Promise<void>;
  signOut: () => Promise<void>;
  refreshProfile: () => Promise<void>;
  /** Fresh access token for API calls, or null. */
  getToken: () => Promise<string | null>;
}

export const AuthContext = createContext<AuthContextValue | null>(null);

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used within AuthProvider');
  return ctx;
}

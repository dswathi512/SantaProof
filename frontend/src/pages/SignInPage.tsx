import { useState, type FormEvent } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';

import { useAuth } from '../auth';
import { authErrorMessage, isValidEmail } from '../auth/messages';
import { Alert, AuthLayout, ConfigNotice, FormField } from '../components/auth-ui';
import { Button } from '../components/ui';
import { isConfigured } from '../config';

type Mode = 'signin' | 'forgot-email' | 'forgot-code';

function safeNext(raw: unknown): string {
  // Only same-app paths — never an absolute URL (open-redirect guard).
  return typeof raw === 'string' && raw.startsWith('/') && !raw.startsWith('//')
    ? raw
    : '/app';
}

export default function SignInPage() {
  const { signIn, requestPasswordReset, confirmPasswordReset } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const next = safeNext(
    (location.state as { from?: string } | null)?.from ??
      new URLSearchParams(location.search).get('next'),
  );

  const [mode, setMode] = useState<Mode>('signin');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [code, setCode] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (!isConfigured()) {
    return (
      <AuthLayout title="Welcome back!" subtitle="Your Christmas surprises are waiting.">
        <ConfigNotice />
      </AuthLayout>
    );
  }

  async function run(fn: () => Promise<void>) {
    setBusy(true);
    setFormError(null);
    setNotice(null);
    setErrors({});
    try {
      await fn();
    } catch (err) {
      setFormError(authErrorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  function validateCredentials(): boolean {
    const e: Record<string, string> = {};
    if (!isValidEmail(email)) e.email = 'Enter a valid email address.';
    if (!password) e.password = 'Enter your password.';
    setErrors(e);
    return Object.keys(e).length === 0;
  }

  async function onSignIn(ev: FormEvent) {
    ev.preventDefault();
    if (!validateCredentials()) return;
    await run(async () => {
      const result = await signIn(email.trim(), password);
      if (result.isSignedIn) {
        navigate(next, { replace: true });
      } else {
        setFormError(
          `Sign-in requires another step (${result.nextStep}). Contact support if this persists.`,
        );
      }
    });
  }

  async function onForgotEmail(ev: FormEvent) {
    ev.preventDefault();
    if (!isValidEmail(email)) {
      setErrors({ email: 'Enter a valid email address.' });
      return;
    }
    await run(async () => {
      await requestPasswordReset(email.trim());
      setNotice('If an account exists for that email, a reset code is on its way.');
      setMode('forgot-code');
    });
  }

  async function onForgotCode(ev: FormEvent) {
    ev.preventDefault();
    const e: Record<string, string> = {};
    if (!code.trim()) e.code = 'Enter the code from your email.';
    if (newPassword.length < 8) e.newPassword = 'Use at least 8 characters.';
    setErrors(e);
    if (Object.keys(e).length) return;
    await run(async () => {
      await confirmPasswordReset(email.trim(), code.trim(), newPassword);
      setMode('signin');
      setPassword('');
      setCode('');
      setNewPassword('');
      setNotice('Password updated — sign in with your new password.');
    });
  }

  return (
    <AuthLayout
      title={mode === 'signin' ? 'Welcome back!' : 'Reset your password'}
      subtitle={
        mode === 'signin'
          ? 'Your Christmas surprises are waiting.'
          : 'We will email you a verification code.'
      }
    >
      {notice && <Alert tone="success">{notice}</Alert>}
      {formError && <Alert>{formError}</Alert>}

      {mode === 'signin' && (
        <form onSubmit={onSignIn} className="mt-4 space-y-4" noValidate>
          <FormField
            id="email"
            label="Email"
            type="email"
            autoComplete="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            error={errors.email}
            required
          />
          <FormField
            id="password"
            label="Password"
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            error={errors.password}
            required
          />
          <div className="text-right">
            <button
              type="button"
              className="font-body text-sm font-bold text-burgundy underline decoration-gold decoration-2 underline-offset-4 hover:text-softred"
              onClick={() => {
                setMode('forgot-email');
                setFormError(null);
                setNotice(null);
              }}
            >
              Forgot password?
            </button>
          </div>
          <Button type="submit" variant="primary" className="w-full" disabled={busy}>
            {busy ? 'Signing in…' : 'Sign In'}
          </Button>
          <p className="text-center font-body text-sm text-burgundy-deep/70">
            New to SantaProof?{' '}
            <Link
              to="/sign-up"
              state={{ from: next }}
              className="font-bold text-burgundy underline decoration-gold decoration-2 underline-offset-4 hover:text-softred"
            >
              Create an account
            </Link>
          </p>
        </form>
      )}

      {mode === 'forgot-email' && (
        <form onSubmit={onForgotEmail} className="mt-4 space-y-4" noValidate>
          <FormField
            id="reset-email"
            label="Email"
            type="email"
            autoComplete="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            error={errors.email}
            required
          />
          <Button type="submit" variant="primary" className="w-full" disabled={busy}>
            {busy ? 'Sending…' : 'Send reset code'}
          </Button>
          <button
            type="button"
            className="w-full text-center font-body text-sm font-bold text-burgundy-deep/70 hover:text-burgundy"
            onClick={() => setMode('signin')}
          >
            Back to sign in
          </button>
        </form>
      )}

      {mode === 'forgot-code' && (
        <form onSubmit={onForgotCode} className="mt-4 space-y-4" noValidate>
          <FormField
            id="reset-code"
            label="Verification code"
            inputMode="numeric"
            autoComplete="one-time-code"
            value={code}
            onChange={(e) => setCode(e.target.value)}
            error={errors.code}
            required
          />
          <FormField
            id="new-password"
            label="New password"
            type="password"
            autoComplete="new-password"
            value={newPassword}
            onChange={(e) => setNewPassword(e.target.value)}
            error={errors.newPassword}
            hint="At least 8 characters."
            required
          />
          <Button type="submit" variant="primary" className="w-full" disabled={busy}>
            {busy ? 'Updating…' : 'Update password'}
          </Button>
          <button
            type="button"
            className="w-full text-center font-body text-sm font-bold text-burgundy-deep/70 hover:text-burgundy"
            onClick={() => setMode('forgot-email')}
          >
            Resend code
          </button>
        </form>
      )}
    </AuthLayout>
  );
}

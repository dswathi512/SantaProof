import { useState, type FormEvent } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';

import { useAuth } from '../auth';
import { authErrorMessage, isValidEmail, MIN_PASSWORD_LENGTH } from '../auth/messages';
import { Alert, AuthLayout, ConfigNotice, FormField } from '../components/auth-ui';
import { Button } from '../components/ui';
import { isConfigured } from '../config';

export default function SignUpPage() {
  const { signUp, confirmSignUp } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const next =
    (location.state as { from?: string } | null)?.from ?? '/app';

  const [step, setStep] = useState<'form' | 'confirm'>('form');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [code, setCode] = useState('');
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (!isConfigured()) {
    return (
      <AuthLayout
        title="Join the celebration"
        subtitle="Create your SantaProof account."
      >
        <ConfigNotice />
      </AuthLayout>
    );
  }

  async function run(fn: () => Promise<void>) {
    setBusy(true);
    setFormError(null);
    setErrors({});
    try {
      await fn();
    } catch (err) {
      setFormError(authErrorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  async function onSignUp(ev: FormEvent) {
    ev.preventDefault();
    const e: Record<string, string> = {};
    if (!isValidEmail(email)) e.email = 'Enter a valid email address.';
    if (password.length < MIN_PASSWORD_LENGTH)
      e.password = `Use at least ${MIN_PASSWORD_LENGTH} characters.`;
    if (confirm !== password) e.confirm = 'Passwords do not match.';
    setErrors(e);
    if (Object.keys(e).length) return;
    await run(async () => {
      const result = await signUp(email.trim(), password);
      if (result.nextStep === 'CONFIRM_SIGN_UP' || !result.userConfirmed) {
        setStep('confirm');
        setNotice('We emailed you a verification code.');
      } else {
        navigate('/sign-in', { state: { from: next } });
      }
    });
  }

  async function onConfirm(ev: FormEvent) {
    ev.preventDefault();
    if (!code.trim()) {
      setErrors({ code: 'Enter the code from your email.' });
      return;
    }
    await run(async () => {
      await confirmSignUp(email.trim(), code.trim());
      navigate('/sign-in', { state: { from: next } });
    });
  }

  return (
    <AuthLayout
      title="Create your account"
      subtitle="One account for every exchange you organize or join."
    >
      {notice && <Alert tone="success">{notice}</Alert>}
      {formError && <Alert>{formError}</Alert>}

      {step === 'form' ? (
        <form onSubmit={onSignUp} className="mt-4 space-y-4" noValidate>
          <FormField
            id="signup-email"
            label="Email"
            type="email"
            autoComplete="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            error={errors.email}
            required
          />
          <FormField
            id="signup-password"
            label="Password"
            type="password"
            autoComplete="new-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            error={errors.password}
            hint={`At least ${MIN_PASSWORD_LENGTH} characters.`}
            required
          />
          <FormField
            id="signup-confirm"
            label="Confirm password"
            type="password"
            autoComplete="new-password"
            value={confirm}
            onChange={(e) => setConfirm(e.target.value)}
            error={errors.confirm}
            required
          />
          <Button type="submit" variant="primary" className="w-full" disabled={busy}>
            {busy ? 'Creating account…' : 'Create Account'}
          </Button>
          <p className="text-center font-body text-sm text-burgundy-deep/70">
            Already have an account?{' '}
            <Link
              to="/sign-in"
              state={{ from: next }}
              className="font-bold text-burgundy underline decoration-gold decoration-2 underline-offset-4 hover:text-softred"
            >
              Sign in
            </Link>
          </p>
        </form>
      ) : (
        <form onSubmit={onConfirm} className="mt-4 space-y-4" noValidate>
          <p className="font-body text-sm text-burgundy-deep/75">
            Enter the verification code we sent to{' '}
            <strong>{email}</strong>.
          </p>
          <FormField
            id="confirm-code"
            label="Verification code"
            inputMode="numeric"
            autoComplete="one-time-code"
            value={code}
            onChange={(e) => setCode(e.target.value)}
            error={errors.code}
            required
          />
          <Button type="submit" variant="primary" className="w-full" disabled={busy}>
            {busy ? 'Confirming…' : 'Confirm account'}
          </Button>
          <button
            type="button"
            className="w-full text-center font-body text-sm font-bold text-burgundy-deep/70 hover:text-burgundy"
            onClick={() => {
              setStep('form');
              setCode('');
            }}
          >
            Use a different email
          </button>
        </form>
      )}
    </AuthLayout>
  );
}

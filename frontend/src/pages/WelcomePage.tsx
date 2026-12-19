import { useState, type FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';

import { useAuth } from '../auth';
import { authErrorMessage, isValidEmail } from '../auth/messages';
import { ApiError } from '../api/client';
import { provisionUser } from '../api/endpoints';
import { Alert, AuthLayout, ConfigNotice, FormField } from '../components/auth-ui';
import { Button } from '../components/ui';
import { isConfigured } from '../config';

/**
 * First-login profile completion. Cognito verifies the email; the
 * backend `POST /users/provision` (identity-scoped route) links the
 * verified `sub` to a new internal user. `email_verified` stays false
 * until a trusted flow confirms it — we prefill but still let the
 * user confirm the address.
 */
export default function WelcomePage() {
  const { user, profileState, refreshProfile, getToken, signOut } = useAuth();
  const navigate = useNavigate();
  const [displayName, setDisplayName] = useState('');
  const [email, setEmail] = useState('');
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (!isConfigured()) {
    return (
      <AuthLayout title="One last step" subtitle="Tell us what to call you.">
        <ConfigNotice />
      </AuthLayout>
    );
  }

  async function onSubmit(ev: FormEvent) {
    ev.preventDefault();
    const e: Record<string, string> = {};
    if (!displayName.trim()) e.displayName = 'Tell us what to call you.';
    if (!isValidEmail(email)) e.email = 'Enter a valid email address.';
    setErrors(e);
    if (Object.keys(e).length) return;

    setBusy(true);
    setFormError(null);
    try {
      const token = await getToken();
      if (!token) throw new ApiError(401, 'unauthenticated');
      await provisionUser(token, {
        email: email.trim(),
        display_name: displayName.trim(),
      });
      await refreshProfile();
      navigate('/app', { replace: true });
    } catch (err) {
      setFormError(authErrorMessage(err));
      setBusy(false);
    }
  }

  return (
    <AuthLayout
      title="Welcome to SantaProof!"
      subtitle="One quick step before the magic begins."
    >
      {profileState === 'loading' && (
        <p className="font-body text-sm text-burgundy-deep/70">
          Checking your account…
        </p>
      )}
      {formError && <Alert>{formError}</Alert>}
      <form onSubmit={onSubmit} className="mt-4 space-y-4" noValidate>
        <FormField
          id="display-name"
          label="Display name"
          autoComplete="name"
          placeholder="e.g. Aunt Carol"
          value={displayName}
          onChange={(e) => setDisplayName(e.target.value)}
          error={errors.displayName}
          required
        />
        <FormField
          id="profile-email"
          label="Email"
          type="email"
          autoComplete="email"
          hint={
            user?.username
              ? `Signed in as ${user.username}`
              : undefined
          }
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          error={errors.email}
          required
        />
        <Button type="submit" variant="primary" className="w-full" disabled={busy}>
          {busy ? 'Saving…' : 'Continue'}
        </Button>
        <button
          type="button"
          className="w-full text-center font-body text-sm font-bold text-burgundy-deep/70 hover:text-burgundy"
          onClick={() => void signOut()}
        >
          Sign out and start over
        </button>
      </form>
    </AuthLayout>
  );
}

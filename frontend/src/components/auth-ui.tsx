/** Shared building blocks for auth screens — split layout, fields, notices. */

import type { InputHTMLAttributes, ReactNode } from 'react';
import { Link } from 'react-router-dom';

import {
  GiftBox,
  Holly,
  OrnamentRow,
  Snowfall,
  Snowflake,
  Tree,
} from './decor';
import { Eyebrow } from './ui';
import { missingConfigVars } from '../config';

const inputBase =
  'w-full rounded-xl border border-cream bg-ivory px-4 py-2.5 font-body ' +
  'text-base text-burgundy-deep placeholder:text-burgundy-deep/40 ' +
  'shadow-inner transition-colors focus:border-gold focus:outline-none ' +
  'focus:ring-2 focus:ring-gold/50';

export function FormField({
  label,
  error,
  hint,
  id,
  ...rest
}: {
  label: string;
  error?: string;
  hint?: string;
  id: string;
} & InputHTMLAttributes<HTMLInputElement>) {
  return (
    <div>
      <label
        htmlFor={id}
        className="mb-1.5 block font-body text-sm font-bold text-burgundy"
      >
        {label}
      </label>
      <input id={id} className={inputBase} aria-invalid={!!error} {...rest} />
      {error ? (
        <p className="mt-1.5 font-body text-sm font-semibold text-softred" role="alert">
          {error}
        </p>
      ) : hint ? (
        <p className="mt-1.5 font-body text-xs text-burgundy-deep/60">{hint}</p>
      ) : null}
    </div>
  );
}

export function Alert({
  tone = 'error',
  children,
}: {
  tone?: 'error' | 'success' | 'info';
  children: ReactNode;
}) {
  const styles = {
    error: 'border-softred/50 bg-softred/10 text-burgundy-deep',
    success: 'border-forest/40 bg-forest/10 text-forest-deep',
    info: 'border-gold/50 bg-gold/15 text-burgundy-deep',
  }[tone];
  return (
    <div
      role={tone === 'error' ? 'alert' : 'status'}
      className={`rounded-xl border px-4 py-3 font-body text-sm font-semibold ${styles}`}
    >
      {children}
    </div>
  );
}

/** Shown when VITE_* env configuration is missing — never fake auth. */
export function ConfigNotice({ compact = false }: { compact?: boolean }) {
  const missing = missingConfigVars();
  return (
    <div className="rounded-2xl border-2 border-gold/60 bg-ivory p-6 shadow-card">
      <h2 className="font-display text-xl font-semibold text-burgundy">
        Almost ready — configuration needed
      </h2>
      <p className="mt-2 font-body text-sm leading-relaxed text-burgundy-deep/75">
        SantaProof connects to Amazon Cognito and the API once the
        deployment values are set. Set these environment variables and
        rebuild:
      </p>
      <ul className="mt-3 space-y-1 font-mono text-xs text-burgundy">
        {missing.map((v) => (
          <li key={v}>• {v}</li>
        ))}
      </ul>
      {!compact && (
        <p className="mt-3 font-body text-xs text-burgundy-deep/60">
          See <code>infra/sam/API_CONTRACT.md</code> for how these values
          are produced during deployment.
        </p>
      )}
    </div>
  );
}

/** Festive left panel for auth pages (desktop) / banner (mobile). */
export function AuthHeroPanel() {
  return (
    <div className="relative hidden flex-col justify-between overflow-hidden bg-burgundy p-10 text-cream lg:flex">
      <OrnamentRow className="pointer-events-none absolute inset-x-0 top-0 h-14" count={6} />
      <Snowfall className="pointer-events-none absolute inset-0" count={12} />
      <Link
        to="/"
        className="relative flex items-center gap-2 font-display text-xl font-semibold text-ivory"
      >
        <GiftBox className="h-7 w-7" wrap="#FFF8E9" ribbon="#D6A85D" />
        SantaProof
      </Link>
      <div className="relative">
        <Eyebrow className="text-gold">Welcome back</Eyebrow>
        <h2 className="mt-2 font-display text-3xl font-semibold leading-snug text-ivory">
          Your Christmas surprises are waiting.
        </h2>
        <p className="mt-3 max-w-sm font-body text-cream/85">
          Sign in to see your exchanges, share wishlists and discover your
          secret recipient.
        </p>
        <div className="mt-8 flex items-end gap-4">
          <Tree className="h-24 w-24" />
          <GiftBox className="mb-2 h-14 w-14" wrap="#FFF8E9" ribbon="#D6A85D" />
          <Holly className="mb-1 h-16 w-16" />
        </div>
      </div>
      <p className="relative font-body text-xs text-cream/60">
        Your assignments stay secret. Even from the organizer.
      </p>
    </div>
  );
}

/** Split-screen shell: festive panel left, form card right. */
export function AuthLayout({
  title,
  subtitle,
  children,
}: {
  title: string;
  subtitle?: string;
  children: ReactNode;
}) {
  return (
    <div className="grid min-h-screen bg-cream lg:grid-cols-2">
      <AuthHeroPanel />
      <main className="flex items-center justify-center px-4 py-12 sm:px-8">
        <div className="w-full max-w-md">
          <div className="mb-6 flex items-center gap-2 lg:hidden">
            <GiftBox className="h-7 w-7" wrap="#651C24" ribbon="#D6A85D" />
            <span className="font-display text-xl font-semibold text-burgundy">
              SantaProof
            </span>
          </div>
          <div className="rounded-3xl border border-cream bg-ivory p-8 shadow-card">
            <Snowflake className="h-6 w-6 text-gold" />
            <h1 className="mt-3 font-display text-3xl font-semibold text-burgundy">
              {title}
            </h1>
            {subtitle && (
              <p className="mt-2 font-body text-burgundy-deep/70">{subtitle}</p>
            )}
            <div className="mt-6">{children}</div>
          </div>
          <p className="mt-6 text-center font-body text-xs text-burgundy-deep/50">
            Privacy-preserving Secret Santa — assignments stay secret, even
            from the organizer.
          </p>
        </div>
      </main>
    </div>
  );
}

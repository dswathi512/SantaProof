/**
 * Shared SantaProof UI primitives — buttons and card surfaces.
 * Visual variants follow the Christmas design tokens; behaviour stays
 * semantic (real <a>/<button> elements, visible focus, no colour-only
 * status).
 */

import type { AnchorHTMLAttributes, ButtonHTMLAttributes, ReactNode } from 'react';

import { buttonClass, type ButtonVariant } from './button-styles';

type CommonProps = {
  variant?: ButtonVariant;
  className?: string;
  children: ReactNode;
};

export function ButtonLink({
  variant = 'primary',
  className = '',
  children,
  ...rest
}: CommonProps & AnchorHTMLAttributes<HTMLAnchorElement>) {
  return (
    <a className={buttonClass(variant, className)} {...rest}>
      {children}
    </a>
  );
}

export function Button({
  variant = 'primary',
  className = '',
  children,
  type = 'button',
  ...rest
}: CommonProps & ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button type={type} className={buttonClass(variant, className)} {...rest}>
      {children}
    </button>
  );
}

/** Warm ivory card with cream border and soft shadow. */
export function Card({
  className = '',
  children,
  ...rest
}: { className?: string; children: ReactNode } & React.HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      className={`rounded-2xl border border-cream bg-ivory shadow-card ${className}`}
      {...rest}
    >
      {children}
    </div>
  );
}

/** Burgundy "featured invitation" card variant. */
export function FeatureCard({
  className = '',
  children,
  ...rest
}: { className?: string; children: ReactNode } & React.HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      className={`frame-double rounded-2xl bg-burgundy text-cream ${className}`}
      {...rest}
    >
      <div className="frame-inner h-full rounded-xl bg-burgundy px-6 py-8">
        {children}
      </div>
    </div>
  );
}

/** Small uppercase section eyebrow label. */
export function Eyebrow({
  className = '',
  children,
}: {
  className?: string;
  children: ReactNode;
}) {
  return (
    <p
      className={`font-body text-xs font-extrabold uppercase tracking-[0.22em] text-gold ${className}`}
    >
      {children}
    </p>
  );
}

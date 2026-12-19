/** Shared class strings for button-styled links and buttons. */

export type ButtonVariant =
  | 'primary'
  | 'secondary'
  | 'ghost'
  | 'cream'
  | 'danger'
  | 'outline';

const base =
  'inline-flex items-center justify-center gap-2 rounded-xl px-5 py-2.5 ' +
  'font-body text-sm font-bold tracking-wide transition-all duration-200 ' +
  'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-gold ' +
  'focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-60 ' +
  'hover:-translate-y-0.5 active:translate-y-0';

const variants: Record<ButtonVariant, string> = {
  // Burgundy primary action
  primary:
    'bg-burgundy text-ivory shadow-card hover:bg-burgundy-dark hover:shadow-lift',
  // Forest green secondary action
  secondary:
    'bg-forest text-ivory shadow-card hover:bg-forest-deep hover:shadow-lift',
  // Outlined on dark backgrounds
  ghost:
    'border-2 border-cream/70 text-cream hover:border-gold hover:text-gold',
  // Cream button on dark sections
  cream:
    'bg-ivory text-burgundy shadow-card hover:bg-cream hover:shadow-lift',
  // Destructive action (remove/cancel)
  danger:
    'bg-softred text-ivory shadow-card hover:bg-burgundy-deep hover:shadow-lift',
  // Outlined on light backgrounds
  outline:
    'border-2 border-burgundy/30 bg-transparent text-burgundy hover:border-burgundy hover:bg-cream/60',
};

export function buttonClass(
  variant: ButtonVariant = 'primary',
  className = '',
): string {
  return `${base} ${variants[variant]} ${className}`;
}

/** Display formatting helpers shared across exchange screens. */

import type { Exchange, OrganizerParticipationMode } from './types';

export function formatBudget(exchange: Exchange): string {
  try {
    return new Intl.NumberFormat(undefined, {
      style: 'currency',
      currency: exchange.currency,
    }).format(exchange.budget_amount);
  } catch {
    return `${exchange.budget_amount} ${exchange.currency}`;
  }
}

export function formatDate(iso: string): string {
  const d = new Date(iso.length === 10 ? `${iso}T00:00:00` : iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString(undefined, {
    year: 'numeric',
    month: 'long',
    day: 'numeric',
  });
}

export const ORGANIZER_MODE_LABELS: Record<
  OrganizerParticipationMode,
  string
> = {
  organizer_only: 'Organize only',
  organizer_and_participant: 'Organize & participate',
};

/** Exchange-domain shared components: status badges, cards, helpers. */

import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';

import type {
  Exchange,
  ExchangeStatus,
  ParticipantStatus,
} from '../types';
import { formatBudget, formatDate, ORGANIZER_MODE_LABELS } from '../format';
import { buttonClass } from './button-styles';
import { Card, Eyebrow } from './ui';
import { GiftBox, Tree } from './decor';

const STATUS_STYLES: Record<ExchangeStatus, string> = {
  draft: 'bg-gold/20 text-burgundy-deep ring-gold/50',
  open: 'bg-forest/15 text-forest-deep ring-forest/40',
  closed: 'bg-burgundy/15 text-burgundy ring-burgundy/40',
  completed: 'bg-forest text-ivory ring-forest',
  cancelled: 'bg-softred/15 text-softred ring-softred/40',
};

const STATUS_LABELS: Record<ExchangeStatus, string> = {
  draft: 'Draft',
  open: 'Open',
  closed: 'Draw complete',
  completed: 'Completed',
  cancelled: 'Cancelled',
};

export function ExchangeStatusBadge({ status }: { status: ExchangeStatus }) {
  return (
    <span
      className={`inline-flex items-center rounded-full px-3 py-1 font-body text-xs font-extrabold uppercase tracking-wider ring-1 ${STATUS_STYLES[status]}`}
    >
      {STATUS_LABELS[status]}
    </span>
  );
}

const PARTICIPANT_STYLES: Record<ParticipantStatus, string> = {
  joined: 'bg-forest/15 text-forest-deep ring-forest/40',
  dropped_out: 'bg-gold/25 text-burgundy-deep ring-gold/60',
  removed: 'bg-softred/15 text-softred ring-softred/40',
};

const PARTICIPANT_LABELS: Record<ParticipantStatus, string> = {
  joined: 'Joined',
  dropped_out: 'Dropped out',
  removed: 'Removed',
};

export function ParticipantStatusBadge({
  status,
}: {
  status: ParticipantStatus;
}) {
  return (
    <span
      className={`inline-flex items-center rounded-full px-2.5 py-0.5 font-body text-xs font-bold ring-1 ${PARTICIPANT_STYLES[status]}`}
    >
      {PARTICIPANT_LABELS[status]}
    </span>
  );
}

export function RoleBadge({ role }: { role: 'organizer' | 'participant' }) {
  return role === 'organizer' ? (
    <span className="inline-flex items-center rounded-full bg-burgundy px-3 py-1 font-body text-xs font-extrabold uppercase tracking-wider text-ivory">
      Organizer
    </span>
  ) : (
    <span className="inline-flex items-center rounded-full bg-forest px-3 py-1 font-body text-xs font-extrabold uppercase tracking-wider text-ivory">
      Participant
    </span>
  );
}

/** Dashboard card for one organized exchange. */
export function ExchangeCard({
  exchange,
  role = 'organizer',
}: {
  exchange: Exchange;
  role?: 'organizer' | 'participant';
}) {
  return (
    <Card className="group flex h-full flex-col p-6 transition-all duration-200 hover:-translate-y-1 hover:shadow-lift">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h3 className="font-display text-xl font-semibold text-burgundy">
            {exchange.name}
          </h3>
          <p className="mt-1 font-body text-sm text-burgundy-deep/60">
            {formatDate(exchange.exchange_date)}
          </p>
        </div>
        <ExchangeStatusBadge status={exchange.status} />
      </div>
      <div className="mt-4 flex flex-wrap items-center gap-2">
        <RoleBadge role={role} />
        <span className="rounded-full bg-cream px-3 py-1 font-body text-xs font-bold text-burgundy-deep ring-1 ring-cream">
          {formatBudget(exchange)}
        </span>
        <span className="rounded-full bg-cream px-3 py-1 font-body text-xs font-bold text-burgundy-deep ring-1 ring-cream">
          {ORGANIZER_MODE_LABELS[exchange.organizer_mode]}
        </span>
      </div>
      <div className="mt-auto pt-5">
        <Link
          to={`/app/exchanges/${encodeURIComponent(exchange.exchange_id)}`}
          className={buttonClass('secondary', 'w-full')}
        >
          View Exchange
        </Link>
      </div>
    </Card>
  );
}

/** Festive empty state for lists with a call to action. */
export function EmptyState({
  title,
  body,
  action,
  icon = 'gift',
}: {
  title: string;
  body: string;
  action?: ReactNode;
  icon?: 'gift' | 'tree';
}) {
  return (
    <div className="flex flex-col items-center rounded-3xl border-2 border-dashed border-gold/50 bg-ivory/60 px-6 py-14 text-center">
      {icon === 'gift' ? (
        <GiftBox className="h-20 w-20" wrap="#651C24" ribbon="#D6A85D" />
      ) : (
        <Tree className="h-24 w-24" />
      )}
      <h3 className="mt-5 font-display text-2xl font-semibold text-burgundy">
        {title}
      </h3>
      <p className="mt-2 max-w-md font-body text-burgundy-deep/70">{body}</p>
      {action && <div className="mt-6">{action}</div>}
    </div>
  );
}

/** Inline error banner with optional retry. */
export function ErrorState({
  message,
  onRetry,
}: {
  message: string;
  onRetry?: () => void;
}) {
  return (
    <div
      role="alert"
      className="flex flex-col items-center gap-3 rounded-2xl border border-softred/40 bg-softred/10 px-6 py-8 text-center"
    >
      <p className="font-body font-bold text-burgundy-deep">{message}</p>
      {onRetry && (
        <button
          type="button"
          onClick={onRetry}
          className={buttonClass('secondary', 'px-5 py-2')}
        >
          Try again
        </button>
      )}
    </div>
  );
}

/** Loading skeleton rows. */
export function LoadingRows({ count = 3 }: { count?: number }) {
  return (
    <div className="grid gap-5 sm:grid-cols-2" aria-busy="true" aria-label="Loading">
      {Array.from({ length: count }, (_, i) => (
        <div
          key={i}
          className="h-44 animate-pulse rounded-2xl border border-cream bg-ivory/70"
        />
      ))}
    </div>
  );
}

/** Small labelled section header used inside detail pages. */
export function SectionTitle({
  eyebrow,
  title,
}: {
  eyebrow?: string;
  title: string;
}) {
  return (
    <div>
      {eyebrow && <Eyebrow>{eyebrow}</Eyebrow>}
      <h2 className="mt-1 font-display text-2xl font-semibold text-burgundy">
        {title}
      </h2>
    </div>
  );
}

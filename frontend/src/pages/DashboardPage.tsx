import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { Link, useNavigate } from 'react-router-dom';

import { useAuth } from '../auth';
import { ApiError } from '../api/client';
import {
  joinExchange,
  listJoinedExchanges,
  listMyExchanges,
  listNotifications,
  markNotificationRead,
} from '../api/endpoints';
import {
  EmptyState,
  ErrorState,
  ExchangeCard,
  LoadingRows,
  SectionTitle,
  buttonClass,
} from '../components';
import { GiftBox, Padlock, Sparkle } from '../components/decor';
import type { Exchange, Notification } from '../types';

type LoadState = 'loading' | 'ready' | 'error';

function errorMessage(err: unknown): string {
  if (err instanceof ApiError) {
    switch (err.code) {
      case 'exchange_not_found':
        return 'No exchange found with that ID.';
      case 'exchange_not_accepting_participants':
        return 'That exchange is not open for new participants.';
      case 'duplicate_participation':
        return 'You are already in that exchange.';
      case 'unauthorized':
        return 'You cannot join that exchange.';
      default:
        return `Something went wrong (${err.status}). Please try again.`;
    }
  }
  return 'Something went wrong. Please try again.';
}

export default function DashboardPage() {
  const { getToken } = useAuth();
  const navigate = useNavigate();
  const [state, setState] = useState<LoadState>('loading');
  const [organized, setOrganized] = useState<Exchange[]>([]);
  const [joined, setJoined] = useState<Exchange[]>([]);
  const [notifications, setNotifications] = useState<Notification[]>([]);
  const [reloadKey, setReloadKey] = useState(0);

  // Join-an-exchange form state
  const [joinId, setJoinId] = useState('');
  const [joinError, setJoinError] = useState<string | null>(null);
  const [joinBusy, setJoinBusy] = useState(false);

  const load = useCallback(async () => {
    setState('loading');
    try {
      const token = await getToken();
      if (!token) throw new ApiError(401, 'unauthenticated');
      const [org, joinedList, notifs] = await Promise.all([
        listMyExchanges(token),
        // Joined exchanges are best-effort: an older backend without the
        // route should not break the whole dashboard.
        listJoinedExchanges(token).catch(() => [] as Exchange[]),
        // Notifications are best-effort for the same reason.
        listNotifications(token).catch(() => [] as Notification[]),
      ]);
      setOrganized(org);
      setJoined(joinedList);
      setNotifications(notifs);
      setState('ready');
    } catch {
      setState('error');
    }
  }, [getToken]);

  useEffect(() => {
    void load();
  }, [load, reloadKey]);

  async function onMarkRead(notification: Notification) {
    if (notification.read_at) return;
    try {
      const token = await getToken();
      if (!token) return;
      await markNotificationRead(token, notification.notification_id);
      setNotifications((prev) =>
        prev.map((n) =>
          n.notification_id === notification.notification_id
            ? { ...n, read_at: new Date().toISOString() }
            : n,
        ),
      );
    } catch {
      // Read-marking is best-effort — the notification stays visible.
    }
  }

  function notificationText(n: Notification): string {
    switch (n.kind) {
      case 'draw_complete':
        return 'Your Secret Santa draw is complete. Your assignment is ready!';
      case 'assignment_updated':
        return 'Your Secret Santa assignment has changed. Please check your updated assignment.';
      case 'recovery_proposed':
        return 'A recovery is in progress for this exchange — your assignment may be updated once it is approved.';
      case 'organizer_review':
        return 'A recovery request needs your review. Open your exchange to review the proposal and take action.';
      default:
        return 'You have a new notification.';
    }
  }

  function exchangeName(exchangeId: string): string | null {
    return (
      organized.find((e) => e.exchange_id === exchangeId)?.name ??
      joined.find((e) => e.exchange_id === exchangeId)?.name ??
      null
    );
  }

  async function onJoin(ev: FormEvent) {
    ev.preventDefault();
    const id = joinId.trim();
    if (!id) {
      setJoinError('Enter the exchange ID you were given.');
      return;
    }
    setJoinBusy(true);
    setJoinError(null);
    try {
      const token = await getToken();
      if (!token) throw new ApiError(401, 'unauthenticated');
      await joinExchange(token, id);
      navigate(`/app/exchanges/${encodeURIComponent(id)}`);
    } catch (err) {
      setJoinError(errorMessage(err));
      setJoinBusy(false);
    }
  }

  return (
    <div className="space-y-10">
      {/* Header */}
      <div className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <SectionTitle
            eyebrow="Your Christmas celebrations"
            title="Your exchanges"
          />
          <p className="mt-2 max-w-xl font-body text-burgundy-deep/70">
            All your Secret Santa exchanges, together in one place.
          </p>
        </div>
        <Link to="/app/exchanges/new" className={buttonClass('primary', 'px-6')}>
          <GiftBox className="h-5 w-5" wrap="#FFF8E9" ribbon="#D6A85D" />
          Create Exchange
        </Link>
      </div>

      {/* My Exchanges — organized + joined, deduplicated by exchange_id */}
      {state === 'loading' && <LoadingRows />}
      {state === 'error' && (
        <ErrorState
          message="We couldn't load your exchanges."
          onRetry={() => setReloadKey((k) => k + 1)}
        />
      )}
      {state === 'ready' && organized.length === 0 && joined.length === 0 && (
        <EmptyState
          title="Your Christmas story starts here."
          body="Create your first Secret Santa exchange and bring everyone together."
          action={
            <Link to="/app/exchanges/new" className={buttonClass('primary', 'px-7 py-3')}>
              Create Your First Exchange
            </Link>
          }
        />
      )}
      {state === 'ready' && organized.length > 0 && (
        <section>
          <h2 className="font-body text-sm font-extrabold uppercase tracking-wider text-burgundy-deep/60">
            Exchanges I organize
          </h2>
          <ul className="mt-3 grid gap-5 sm:grid-cols-2">
            {organized.map((ex) => (
              <li key={ex.exchange_id}>
                <ExchangeCard exchange={ex} role="organizer" />
              </li>
            ))}
          </ul>
        </section>
      )}
      {state === 'ready' &&
        joined.filter((j) => !organized.some((o) => o.exchange_id === j.exchange_id))
          .length > 0 && (
        <section>
          <h2 className="font-body text-sm font-extrabold uppercase tracking-wider text-burgundy-deep/60">
            Exchanges I have joined
          </h2>
          <ul className="mt-3 grid gap-5 sm:grid-cols-2">
            {joined
              .filter(
                (j) => !organized.some((o) => o.exchange_id === j.exchange_id),
              )
              .map((ex) => (
                <li key={ex.exchange_id}>
                  <ExchangeCard exchange={ex} role="participant" />
                </li>
              ))}
          </ul>
        </section>
      )}

      {/* Notifications — generic participant-safe alerts only */}
      {state === 'ready' && notifications.length > 0 && (
        <section>
          <h2 className="font-body text-sm font-extrabold uppercase tracking-wider text-burgundy-deep/60">
            Notifications
          </h2>
          <ul className="mt-3 space-y-2">
            {notifications.map((n) => {
              const name = exchangeName(n.exchange_id);
              // Draw/assignment alerts deep-link to the reveal screen
              // so the participant lands on their own assignment;
              // everything else goes to the exchange.
              const to =
                n.kind === 'draw_complete' ||
                n.kind === 'assignment_updated'
                  ? `/app/exchanges/${encodeURIComponent(n.exchange_id)}/reveal`
                  : n.kind === 'organizer_review'
                    ? `/app/exchanges/${encodeURIComponent(n.exchange_id)}/recovery`
                    : `/app/exchanges/${encodeURIComponent(n.exchange_id)}`;
              return (
                <li key={n.notification_id}>
                  <Link
                    to={to}
                    onClick={() => void onMarkRead(n)}
                    className={`flex items-center justify-between gap-3 rounded-xl border px-4 py-3 font-body text-sm shadow-card transition-colors ${
                      n.read_at
                        ? 'border-cream bg-cream/40 text-burgundy-deep/70'
                        : 'border-gold/50 bg-gold/10 font-bold text-burgundy-deep hover:bg-gold/20'
                    }`}
                  >
                    <span>
                      {notificationText(n)}
                      {name && (
                        <span className="ml-2 font-body text-xs font-bold text-burgundy-deep/60">
                          · {name}
                        </span>
                      )}
                    </span>
                    <span className="shrink-0 text-xs text-burgundy-deep/60">
                      {new Date(n.created_at).toLocaleDateString()}
                    </span>
                  </Link>
                </li>
              );
            })}
          </ul>
        </section>
      )}

      {/* Joined exchanges note + join flow */}
      <section className="rounded-3xl border border-cream bg-ivory p-6 shadow-card sm:p-8">
        <div className="flex items-start gap-4">
          <span className="grid h-12 w-12 shrink-0 place-items-center rounded-xl bg-forest text-ivory">
            <Sparkle className="h-6 w-6" />
          </span>
          <div>
            <h2 className="font-display text-xl font-semibold text-burgundy">
              Joining an exchange
            </h2>
            <p className="mt-1 max-w-2xl font-body text-sm text-burgundy-deep/70">
              Enter the exchange ID your organizer shared with you — or open
              the invitation link they sent. You can only join while the
              exchange is open — and once you join, the exchange appears
              whenever you open its link.
            </p>
          </div>
        </div>
        <form onSubmit={onJoin} className="mt-5 flex flex-col gap-3 sm:flex-row" noValidate>
          <label htmlFor="join-exchange-id" className="sr-only">
            Exchange ID
          </label>
          <input
            id="join-exchange-id"
            type="text"
            value={joinId}
            onChange={(e) => setJoinId(e.target.value)}
            placeholder="ex-…"
            autoComplete="off"
            className="w-full flex-1 rounded-xl border border-cream bg-ivory px-4 py-2.5 font-mono text-sm text-burgundy-deep shadow-inner placeholder:text-burgundy-deep/40 focus:border-gold focus:outline-none focus:ring-2 focus:ring-gold/50"
          />
          <button
            type="submit"
            disabled={joinBusy}
            className={buttonClass('secondary', 'px-6')}
          >
            {joinBusy ? 'Joining…' : 'Join Exchange'}
          </button>
        </form>
        {joinError && (
          <p role="alert" className="mt-3 font-body text-sm font-bold text-softred">
            {joinError}
          </p>
        )}
      </section>

      {/* Privacy reassurance */}
      <p className="flex items-center justify-center gap-2 font-body text-xs text-burgundy-deep/60">
        <Padlock className="h-4 w-4 text-gold" />
        Assignment details are never shown here — each participant sees only
        their own.
      </p>
    </div>
  );
}

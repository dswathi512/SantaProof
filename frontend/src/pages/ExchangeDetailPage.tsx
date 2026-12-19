import { useCallback, useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';

import { useAuth } from '../auth';
import { ApiError } from '../api/client';
import {
  getExchange,
  listMyExchanges,
  listParticipants,
  listRestrictions,
  runDraw,
  transitionExchange,
  updateExchangeSettings,
  updateParticipantStatus,
} from '../api/endpoints';
import {
  EmptyState,
  ErrorState,
  ExchangeStatusBadge,
  LoadingRows,
  ParticipantStatusBadge,
  RoleBadge,
  SectionTitle,
  buttonClass,
} from '../components';
import { formatBudget, formatDate, ORGANIZER_MODE_LABELS } from '../format';
import { Alert, FormField } from '../components/auth-ui';
import { Button, Card } from '../components/ui';
import { Bell, GiftBox, Padlock, Tree } from '../components/decor';
import type {
  Exchange,
  ExchangeStatus,
  Participant,
  Restriction,
} from '../types';

type LoadState = 'loading' | 'ready' | 'error' | 'notfound';

function apiMessage(err: unknown, fallback: string): string {
  if (err instanceof ApiError) {
    switch (err.code) {
      case 'exchange_not_found':
      case 'participant_not_found':
        return 'That exchange or participant could not be found.';
      case 'unauthorized':
        return 'You are not allowed to do that.';
      case 'duplicate_participation':
        return 'You are already in that exchange.';
      case 'invalid_lifecycle_transition':
        return 'That status change is not allowed from the current state.';
      case 'invalid_participant_transition':
        return 'That participant status change is not allowed.';
      case 'draw_already_exists':
        return 'This exchange already has a draw.';
      case 'infeasible_draw':
        return 'The draw could not be completed with the current participants and restrictions.';
      case 'orphaned_generation':
        return 'This exchange needs manual reconciliation before a new draw.';
      default:
        return `${fallback} (${err.status})`;
    }
  }
  return fallback;
}

/** Organizer actions allowed per lifecycle state — mirrors the backend
 *  _TRANSITIONS table plus the OPEN-only draw. */
const TRANSITION_ACTIONS: Partial<
  Record<ExchangeStatus, { target: ExchangeStatus; label: string; danger?: boolean }[]>
> = {
  draft: [{ target: 'open', label: 'Open exchange' }],
  open: [
    { target: 'closed', label: 'Close exchange (no draw)' },
    { target: 'cancelled', label: 'Cancel exchange', danger: true },
  ],
  closed: [{ target: 'completed', label: 'Mark completed' }],
};

export default function ExchangeDetailPage() {
  const { exchangeId = '' } = useParams();
  const { getToken } = useAuth();

  const [state, setState] = useState<LoadState>('loading');
  const [exchange, setExchange] = useState<Exchange | null>(null);
  const [participants, setParticipants] = useState<Participant[]>([]);
  const [restrictions, setRestrictions] = useState<Restriction[]>([]);
  const [isOrganizer, setIsOrganizer] = useState(false);
  const [canSeeRestrictions, setCanSeeRestrictions] = useState(false);
  const [reloadKey, setReloadKey] = useState(0);
  const [actionError, setActionError] = useState<string | null>(null);
  const [actionBusy, setActionBusy] = useState<string | null>(null);

  // Edit-settings form
  const [editing, setEditing] = useState(false);
  const [editName, setEditName] = useState('');
  const [editBudget, setEditBudget] = useState('');
  const [editCurrency, setEditCurrency] = useState('');
  const [editDate, setEditDate] = useState('');

  const load = useCallback(async () => {
    setState('loading');
    setActionError(null);
    try {
      const token = await getToken();
      if (!token) throw new ApiError(401, 'unauthenticated');

      const ex = await getExchange(token, exchangeId);
      setExchange(ex);

      // Role: organizer iff this exchange appears in the caller's
      // organized list (GET /exchanges is organizer-scoped).
      const organized = await listMyExchanges(token).catch(() => []);
      const organizer = organized.some((e) => e.exchange_id === ex.exchange_id);
      setIsOrganizer(organizer);

      const [roster, restr] = await Promise.all([
        listParticipants(token, exchangeId).catch(() => [] as Participant[]),
        // Restrictions require JOINED participant status; organizer-only
        // actors get 403 — treat as "not available" rather than fatal.
        listRestrictions(token, exchangeId).catch((err: unknown) => {
          if (err instanceof ApiError && (err.status === 403 || err.status === 401)) {
            return null;
          }
          throw err;
        }),
      ]);
      setParticipants(roster);
      setCanSeeRestrictions(restr !== null);
      setRestrictions(restr ?? []);
      setState('ready');
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) {
        setState('notfound');
      } else {
        setState('error');
      }
    }
  }, [getToken, exchangeId]);

  useEffect(() => {
    void load();
  }, [load, reloadKey]);

  function startEdit() {
    if (!exchange) return;
    setEditName(exchange.name);
    setEditBudget(String(exchange.budget_amount));
    setEditCurrency(exchange.currency);
    setEditDate(exchange.exchange_date.slice(0, 10));
    setEditing(true);
  }

  async function saveSettings() {
    if (!exchange) return;
    setActionBusy('settings');
    setActionError(null);
    try {
      const token = await getToken();
      if (!token) throw new ApiError(401, 'unauthenticated');
      const updated = await updateExchangeSettings(token, exchange.exchange_id, {
        name: editName.trim(),
        budget_amount: Number(editBudget),
        currency: editCurrency.trim().toUpperCase(),
        exchange_date: editDate,
      });
      setExchange(updated);
      setEditing(false);
    } catch (err) {
      setActionError(apiMessage(err, "We couldn't save the settings."));
    } finally {
      setActionBusy(null);
    }
  }

  async function doTransition(target: ExchangeStatus, label: string) {
    if (!exchange) return;
    if (label.toLowerCase().includes('cancel') && !window.confirm(`Cancel "${exchange.name}"? This cannot be undone.`)) {
      return;
    }
    setActionBusy(`transition:${target}`);
    setActionError(null);
    try {
      const token = await getToken();
      if (!token) throw new ApiError(401, 'unauthenticated');
      const updated = await transitionExchange(token, exchange.exchange_id, target);
      setExchange(updated);
    } catch (err) {
      setActionError(apiMessage(err, "We couldn't update the exchange."));
    } finally {
      setActionBusy(null);
    }
  }

  async function doDraw() {
    if (!exchange) return;
    if (!window.confirm('Run the draw now? This closes sign-ups and creates the assignments.')) {
      return;
    }
    setActionBusy('draw');
    setActionError(null);
    try {
      const token = await getToken();
      if (!token) throw new ApiError(401, 'unauthenticated');
      const updated = await runDraw(token, exchange.exchange_id);
      setExchange(updated);
    } catch (err) {
      setActionError(apiMessage(err, "The draw couldn't be completed."));
    } finally {
      setActionBusy(null);
    }
  }

  async function removeParticipant(participant: Participant) {
    if (!exchange) return;
    if (!window.confirm('Remove this participant from the exchange?')) return;
    setActionBusy(`participant:${participant.participant_id}`);
    setActionError(null);
    try {
      const token = await getToken();
      if (!token) throw new ApiError(401, 'unauthenticated');
      const updated = await updateParticipantStatus(
        token,
        exchange.exchange_id,
        participant.participant_id,
        'removed',
      );
      setParticipants((prev) =>
        prev.map((p) => (p.participant_id === updated.participant_id ? updated : p)),
      );
    } catch (err) {
      setActionError(apiMessage(err, "We couldn't update that participant."));
    } finally {
      setActionBusy(null);
    }
  }

  // -- render ---------------------------------------------------------------

  if (state === 'loading') {
    return (
      <div className="space-y-6">
        <LoadingRows count={2} />
      </div>
    );
  }
  if (state === 'notfound') {
    return (
      <EmptyState
        icon="tree"
        title="This exchange isn't available."
        body="It may not exist, or you may not have access to it."
        action={
          <Link to="/app" className={buttonClass('secondary', 'px-6')}>
            Back to your exchanges
          </Link>
        }
      />
    );
  }
  if (state === 'error' || !exchange) {
    return (
      <ErrorState
        message="We couldn't load this exchange."
        onRetry={() => setReloadKey((k) => k + 1)}
      />
    );
  }

  const joinedCount = participants.filter((p) => p.participation_status === 'joined').length;
  const settingsEditable =
    exchange.status === 'draft' || exchange.status === 'open';

  return (
    <div className="space-y-8">
      <Link
        to="/app"
        className="font-body text-sm font-bold text-burgundy-deep/70 hover:text-burgundy"
      >
        ← Back to your exchanges
      </Link>

      {/* Header card */}
      <section className="overflow-hidden rounded-3xl border-2 border-cream bg-ivory shadow-card">
        <div className="bg-burgundy px-6 py-5 text-ivory sm:px-8">
          <div className="flex flex-wrap items-center gap-3">
            <h1 className="font-display text-3xl font-semibold">{exchange.name}</h1>
            <ExchangeStatusBadge status={exchange.status} />
            <RoleBadge role={isOrganizer ? 'organizer' : 'participant'} />
          </div>
        </div>
        <div className="grid gap-4 px-6 py-6 sm:grid-cols-2 sm:px-8 lg:grid-cols-4">
          <div>
            <p className="font-body text-xs font-extrabold uppercase tracking-wider text-burgundy-deep/60">
              Exchange date
            </p>
            <p className="mt-1 font-body font-bold text-burgundy-deep">
              {formatDate(exchange.exchange_date)}
            </p>
          </div>
          <div>
            <p className="font-body text-xs font-extrabold uppercase tracking-wider text-burgundy-deep/60">
              Budget
            </p>
            <p className="mt-1 font-body font-bold text-burgundy-deep">
              {formatBudget(exchange)}
            </p>
          </div>
          <div>
            <p className="font-body text-xs font-extrabold uppercase tracking-wider text-burgundy-deep/60">
              Your role in this exchange
            </p>
            <p className="mt-1 font-body font-bold text-burgundy-deep">
              {ORGANIZER_MODE_LABELS[exchange.organizer_mode]}
            </p>
          </div>
          <div>
            <p className="font-body text-xs font-extrabold uppercase tracking-wider text-burgundy-deep/60">
              Participants
            </p>
            <p className="mt-1 font-body font-bold text-burgundy-deep">
              {joinedCount} joined
              {participants.length > joinedCount &&
                ` · ${participants.length - joinedCount} inactive`}
            </p>
          </div>
        </div>
      </section>

      {/* Participant quick actions */}
      <nav aria-label="Exchange actions" className="flex flex-wrap gap-3">
        <Link
          to={`/app/exchanges/${encodeURIComponent(exchangeId)}/wishlist`}
          className={buttonClass('secondary', 'px-5 py-2.5')}
        >
          My wishlist
        </Link>
        <Link
          to={`/app/exchanges/${encodeURIComponent(exchangeId)}/reveal`}
          className={buttonClass('primary', 'px-5 py-2.5')}
        >
          Reveal my recipient
        </Link>
        <Link
          to={`/app/exchanges/${encodeURIComponent(exchangeId)}/recovery`}
          className={buttonClass('outline', 'px-5 py-2.5')}
        >
          Dropout &amp; recovery
        </Link>
      </nav>

      {actionError && <Alert tone="error">{actionError}</Alert>}

      {/* Organizer controls */}
      {isOrganizer && (
        <section className="rounded-3xl border border-cream bg-ivory p-6 shadow-card sm:p-8">
          <SectionTitle eyebrow="Organizer controls" title="Manage this exchange" />
          <p className="mt-1 font-body text-sm text-burgundy-deep/70">
            Organizer actions available while the exchange is{' '}
            {exchange.status === 'draft' && 'in draft'}
            {exchange.status === 'open' && 'open for sign-ups'}
            {exchange.status === 'closed' && 'drawn (closed)'}
            {exchange.status === 'completed' && 'completed'}
            {exchange.status === 'cancelled' && 'cancelled'}.
          </p>

          {settingsEditable && !editing && (
            <div className="mt-4 flex flex-wrap gap-3">
              <Button variant="secondary" onClick={startEdit}>
                Edit settings
              </Button>
            </div>
          )}

          {editing && (
            <Card className="mt-5 p-5">
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  void saveSettings();
                }}
                className="space-y-4"
                noValidate
              >
                <FormField
                  id="edit-name"
                  label="Exchange name"
                  value={editName}
                  onChange={(e) => setEditName(e.target.value)}
                />
                <div className="grid gap-4 sm:grid-cols-3">
                  <FormField
                    id="edit-budget"
                    label="Budget"
                    type="number"
                    min="0"
                    step="0.01"
                    value={editBudget}
                    onChange={(e) => setEditBudget(e.target.value)}
                  />
                  <FormField
                    id="edit-currency"
                    label="Currency"
                    value={editCurrency}
                    onChange={(e) => setEditCurrency(e.target.value.toUpperCase())}
                    maxLength={3}
                  />
                  <FormField
                    id="edit-date"
                    label="Exchange date"
                    type="date"
                    value={editDate}
                    onChange={(e) => setEditDate(e.target.value)}
                  />
                </div>
                <div className="flex gap-3">
                  <Button type="submit" disabled={actionBusy === 'settings'}>
                    {actionBusy === 'settings' ? 'Saving…' : 'Save settings'}
                  </Button>
                  <Button
                    variant="outline"
                    onClick={() => setEditing(false)}
                    type="button"
                  >
                    Cancel
                  </Button>
                </div>
              </form>
            </Card>
          )}

          <div className="mt-5 flex flex-wrap gap-3">
            {(TRANSITION_ACTIONS[exchange.status] ?? []).map((a) => (
              <button
                key={a.target}
                type="button"
                disabled={actionBusy !== null}
                onClick={() => void doTransition(a.target, a.label)}
                className={buttonClass(
                  a.danger ? 'danger' : 'secondary',
                  'px-5 py-2.5',
                )}
              >
                {actionBusy === `transition:${a.target}` ? 'Working…' : a.label}
              </button>
            ))}
            {exchange.status === 'open' && exchange.active_generation == null && (
              <button
                type="button"
                disabled={actionBusy !== null}
                onClick={() => void doDraw()}
                className={buttonClass('primary', 'px-5 py-2.5')}
              >
                {actionBusy === 'draw' ? 'Drawing…' : 'Run the draw'}
              </button>
            )}
          </div>
        </section>
      )}

      {/* Participants */}
      <section className="rounded-3xl border border-cream bg-ivory p-6 shadow-card sm:p-8">
        <SectionTitle eyebrow="Roster" title="Participants" />
        {participants.length === 0 ? (
          <p className="mt-4 font-body text-sm text-burgundy-deep/70">
            No participants yet. Share the exchange ID while the exchange is
            open so friends can join.
          </p>
        ) : (
          <ul className="mt-5 grid gap-3 sm:grid-cols-2">
            {participants.map((p) => (
              <li
                key={p.participant_id}
                className="flex items-center justify-between gap-3 rounded-2xl border border-cream bg-ivory px-4 py-3"
              >
                <div className="flex items-center gap-3">
                  <span className="grid h-10 w-10 place-items-center rounded-full bg-burgundy font-display text-sm font-semibold text-ivory">
                    {p.participant_id.slice(-2).toUpperCase()}
                  </span>
                  <div>
                    <p className="font-body text-sm font-extrabold text-burgundy-deep">
                      Participant {p.participant_id.slice(-6)}
                    </p>
                    <p className="font-body text-xs text-burgundy-deep/60">
                      Joined {formatDate(p.joined_at)}
                    </p>
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  <ParticipantStatusBadge status={p.participation_status} />
                  {isOrganizer &&
                    p.participation_status === 'joined' &&
                    exchange.status !== 'completed' &&
                    exchange.status !== 'cancelled' && (
                      <button
                        type="button"
                        disabled={actionBusy !== null}
                        onClick={() => void removeParticipant(p)}
                        className="font-body text-xs font-bold text-softred hover:underline disabled:opacity-50"
                      >
                        Remove
                      </button>
                    )}
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>

      {/* Restrictions */}
      <section className="rounded-3xl border border-cream bg-ivory p-6 shadow-card sm:p-8">
        <SectionTitle
          eyebrow="Gift restrictions"
          title="Who can't buy for whom"
        />
        {!canSeeRestrictions ? (
          <p className="mt-4 flex items-center gap-2 font-body text-sm text-burgundy-deep/70">
            <Padlock className="h-4 w-4 shrink-0 text-gold" />
            Restrictions are set by participants — as organizer-only you
            manage the exchange but don&apos;t join the draw.
          </p>
        ) : restrictions.length === 0 ? (
          <p className="mt-4 font-body text-sm text-burgundy-deep/70">
            No restrictions yet. Participants can exclude specific pairings
            from the draw.
          </p>
        ) : (
          <ul className="mt-5 space-y-2">
            {restrictions.map((r) => (
              <li
                key={`${r.giver_id}->${r.recipient_id}`}
                className="flex items-center gap-3 rounded-2xl border border-cream bg-cream/50 px-4 py-3 font-body text-sm text-burgundy-deep"
              >
                <Bell className="h-4 w-4 shrink-0 text-softred" />
                <span>
                  Participant {r.giver_id.slice(-6)} cannot buy
                  for participant {r.recipient_id.slice(-6)}
                </span>
              </li>
            ))}
          </ul>
        )}
        {canSeeRestrictions && (
          <p className="mt-4 font-body text-xs text-burgundy-deep/60">
            Adding restrictions requires your own participant ID, which the
            API doesn&apos;t currently expose to clients — coming in a later
            update.
          </p>
        )}
      </section>

      <p className="flex items-center justify-center gap-2 font-body text-xs text-burgundy-deep/50">
        <GiftBox className="h-4 w-4 text-gold" />
        Assignments are never listed here — every participant sees only their
        own.
        <Tree className="h-4 w-4 text-forest" />
      </p>
    </div>
  );
}

import { useCallback, useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';

import { useAuth } from '../auth';
import { ApiError } from '../api/client';
import {
  getAssignedWishlist,
  getExchange,
  getMyAssignment,
  getMyGiftProgress,
  listNotifications,
  listParticipants,
  putMyGiftProgress,
  requestDropout,
} from '../api/endpoints';
import {
  EmptyState,
  ErrorState,
  LoadingRows,
  buttonClass,
} from '../components';
import { Snowflake } from '../components/decor';
import { Button, Card } from '../components/ui';
import {
  Bell,
  GiftBox,
  Holly,
  Padlock,
  Snowman,
  Sparkle,
  Tree,
} from '../components/decor';
import type {
  DropoutOutcome,
  Exchange,
  GiftProgress,
  GiftStatus,
  MyAssignment,
  Notification,
  Participant,
  RecoveryStatus,
  Wishlist,
} from '../types';

type LoadState = 'loading' | 'ready' | 'error' | 'notfound' | 'unavailable';

const GIFT_STATUS_OPTIONS: { value: GiftStatus; label: string }[] = [
  { value: 'not_started', label: 'Not started' },
  { value: 'planning', label: 'Planning' },
  { value: 'purchased', label: 'Purchased' },
  { value: 'wrapped_ready', label: 'Wrapped and ready' },
];

function giftStatusLabel(status: GiftStatus | undefined): string {
  return GIFT_STATUS_OPTIONS.find((o) => o.value === status)?.label ?? '—';
}

/** Participant-facing dropout outcome messages — describe the recovery
 *  result only; proposal details stay organizer-only. */
const DROPOUT_MESSAGES: Record<RecoveryStatus, string> = {
  success:
    'Your dropout has been recorded and the recovery plan was activated automatically.',
  requires_approval:
    'Your dropout has been recorded. The recovery plan is waiting for organizer approval.',
  no_valid_plan:
    'Your dropout has been recorded, but recovery planning could not be completed. The existing draw has been preserved. The organizer may need to retry recovery.',
  failed:
    'Your dropout has been recorded, but recovery planning could not be completed. The existing draw has been preserved. The organizer may need to retry recovery.',
};

function dropoutErrorMessage(err: unknown): string {
  if (err instanceof ApiError) {
    switch (err.code) {
      case 'recovery_pending':
        return 'A recovery is already in progress for this exchange — please check back soon.';
      case 'invalid_lifecycle_transition':
      case 'no_active_generation':
        return 'Dropout is only possible after the draw has run.';
      case 'invalid_participant_transition':
        return 'You have already dropped out of this exchange.';
      case 'unauthorized':
        return 'You are not allowed to drop out of this exchange.';
      case 'participant_not_found':
      case 'exchange_not_found':
        return 'This exchange is no longer available to you.';
      default:
        return `Something went wrong (${err.status}). Please try again.`;
    }
  }
  return 'Something went wrong. Please try again.';
}

/** Display-name resolution — names come only from authorized
 *  participant/profile data (the JOINED-accessible roster). Internal
 *  participant IDs are never shown as a substitute for a name; the
 *  fallback is a clear label, matching the roster's own convention. */
function displayNameOf(
  names: Map<string, string>,
  participantId: string,
): string {
  return names.get(participantId)?.trim() || 'Unnamed participant';
}

export default function AssignmentPage() {
  const { exchangeId = '' } = useParams();
  const { getToken, profile } = useAuth();

  const [state, setState] = useState<LoadState>('loading');
  const [exchange, setExchange] = useState<Exchange | null>(null);
  const [assignment, setAssignment] = useState<MyAssignment | null>(null);
  // participant_id -> display_name, resolved via the authorized roster.
  const [names, setNames] = useState<Map<string, string>>(new Map());
  // Unread assignment-update notices for this exchange drive the
  // "assignment has changed" banner — generic text only.
  const [assignmentUpdated, setAssignmentUpdated] = useState(false);
  const [notDrawn, setNotDrawn] = useState(false);
  const [reloadKey, setReloadKey] = useState(0);

  const [revealed, setRevealed] = useState(false);
  const [recipientWishlist, setRecipientWishlist] =
    useState<Wishlist | null | undefined>(undefined); // undefined = not fetched
  const [wishlistError, setWishlistError] = useState(false);

  // Gift progress — the caller's own record only.
  const [giftProgress, setGiftProgress] = useState<GiftProgress | null>(null);
  const [giftStatus, setGiftStatus] = useState<GiftStatus>('not_started');
  const [giftBusy, setGiftBusy] = useState(false);
  const [giftSaved, setGiftSaved] = useState(false);
  const [giftError, setGiftError] = useState<string | null>(null);

  // Dropout — reuses the existing self-service recovery endpoint; the
  // backend resolves the actor from the JWT and runs the normal
  // plan_recovery flow (auto-activate or pending proposal).
  const [confirmDropout, setConfirmDropout] = useState(false);
  const [dropoutBusy, setDropoutBusy] = useState(false);
  const [dropoutError, setDropoutError] = useState<string | null>(null);
  const [dropoutResult, setDropoutResult] = useState<DropoutOutcome | null>(
    null,
  );

  const load = useCallback(async () => {
    setState('loading');
    setRevealed(false);
    setRecipientWishlist(undefined);
    setWishlistError(false);
    try {
      const token = await getToken();
      if (!token) throw new ApiError(401, 'unauthenticated');
      const [ex, mine, roster, notifs] = await Promise.all([
        getExchange(token, exchangeId),
        getMyAssignment(token, exchangeId),
        // Roster is authorized for JOINED participants and carries
        // display_name — the only sanctioned source of other
        // participants' names.
        listParticipants(token, exchangeId).catch(() => [] as Participant[]),
        // Notifications are best-effort — the banner simply won't
        // appear if the endpoint is unavailable.
        listNotifications(token).catch(() => [] as Notification[]),
      ]);
      setNames(
        new Map(
          roster
            .filter((p) => p.display_name?.trim())
            .map((p) => [p.participant_id, p.display_name as string]),
        ),
      );
      setAssignmentUpdated(
        notifs.some(
          (n) =>
            n.kind === 'assignment_updated' &&
            n.exchange_id === exchangeId &&
            !n.read_at,
        ),
      );
      setExchange(ex);
      if (mine === null) {
        // No assignment: either the draw hasn't run, or the caller has
        // none (dropped/removed/inconsistent generation).
        setNotDrawn(ex.status === 'draft' || ex.status === 'open');
        setState('unavailable');
        return;
      }
      setAssignment(mine);
      // Gift progress rides along with the assignment — a null result
      // simply means no record has been saved yet.
      const progress = await getMyGiftProgress(token, exchangeId).catch(
        () => null,
      );
      setGiftProgress(progress);
      setGiftStatus(progress?.status ?? 'not_started');
      setGiftSaved(false);
      setGiftError(null);
      setState('ready');
    } catch (err) {
      if (err instanceof ApiError) {
        if (err.status === 404) setState('notfound');
        else if (err.code === 'assignments_unavailable') setState('unavailable');
        else if (err.status === 403) setState('unavailable');
        else setState('error');
      } else {
        setState('error');
      }
    }
  }, [getToken, exchangeId]);

  useEffect(() => {
    void load();
  }, [load, reloadKey]);

  async function onConfirmDropout() {
    if (dropoutBusy) return; // duplicate submissions are ignored
    setDropoutBusy(true);
    setDropoutError(null);
    try {
      const token = await getToken();
      if (!token) throw new ApiError(401, 'unauthenticated');
      const result = await requestDropout(token, exchangeId);
      setDropoutResult(result);
      setConfirmDropout(false);
    } catch (err) {
      // Keep the confirmation panel open so the error is visible and
      // the participant can retry or cancel.
      setDropoutError(dropoutErrorMessage(err));
    } finally {
      setDropoutBusy(false);
    }
  }

  async function onSaveGiftStatus() {
    setGiftBusy(true);
    setGiftError(null);
    setGiftSaved(false);
    try {
      const token = await getToken();
      if (!token) throw new ApiError(401, 'unauthenticated');
      const updated = await putMyGiftProgress(token, exchangeId, {
        status: giftStatus,
      });
      setGiftProgress(updated);
      setGiftStatus(updated.status);
      setGiftSaved(true);
    } catch (err) {
      if (err instanceof ApiError && err.code === 'no_active_generation') {
        setGiftError('The draw is being updated — try again in a moment.');
      } else {
        setGiftError("We couldn't save your gift status. Please try again.");
      }
    } finally {
      setGiftBusy(false);
    }
  }

  async function onReveal() {
    setRevealed(true);
    // Fetch the assigned recipient's wishlist only after the reveal —
    // it is the single authorized cross-participant read.
    try {
      const token = await getToken();
      if (!token) throw new ApiError(401, 'unauthenticated');
      setRecipientWishlist(await getAssignedWishlist(token, exchangeId));
    } catch {
      setWishlistError(true);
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
  if (state === 'unavailable') {
    return (
      <div className="mx-auto max-w-xl">
        <EmptyState
          icon="gift"
          title={
            notDrawn
              ? 'The draw hasn\u2019t happened yet.'
              : 'No assignment to reveal.'
          }
          body={
            notDrawn
              ? 'Your organizer will run the draw once sign-ups close. Check back afterwards — your surprise will be waiting here.'
              : 'Assignments appear here once the draw runs and you\u2019re an active participant. If you left or were removed, there\u2019s nothing to reveal.'
          }
          action={
            <Link
              to={`/app/exchanges/${encodeURIComponent(exchangeId)}`}
              className={buttonClass('secondary', 'px-6')}
            >
              Back to exchange
            </Link>
          }
        />
      </div>
    );
  }
  if (state === 'error' || !exchange || !assignment) {
    return (
      <ErrorState
        message="We couldn't load your assignment."
        onRetry={() => setReloadKey((k) => k + 1)}
      />
    );
  }

  // Dropout is only possible once the draw has run (CLOSED/COMPLETED
  // with an active generation) — same gate the backend enforces.
  const canDropout =
    !dropoutResult &&
    (exchange.status === 'closed' || exchange.status === 'completed') &&
    exchange.active_generation != null;

  // The participant's own registered display name — never an internal
  // ID or email. Falls back to a friendly greeting, not a fake name.
  const myName = profile?.display_name?.trim() || 'there';
  const recipientName = displayNameOf(
    names,
    assignment.recipient_participant_id,
  );

  return (
    <div className="mx-auto max-w-2xl">
      <div className="flex items-center justify-between gap-4">
        <Link
          to={`/app/exchanges/${encodeURIComponent(exchangeId)}`}
          className="font-body text-sm font-bold text-cream/80 hover:text-ivory"
        >
          ← Back to exchange
        </Link>
        {canDropout && (
          <Button
            variant="outline"
            onClick={() => {
              setDropoutError(null);
              setConfirmDropout(true);
            }}
          >
            Drop out
          </Button>
        )}
      </div>

      <h1 className="mt-4 font-display text-2xl font-semibold text-ivory">
        Hi, {myName}
      </h1>

      {/* Assignment changed — generic notice only; never reveals the
          previous or new recipient. */}
      {assignmentUpdated && !dropoutResult && (
        <div className="mt-3 rounded-2xl border border-gold/50 bg-gold/15 px-5 py-3">
          <p className="font-body text-sm font-bold text-ivory">
            Your Secret Santa assignment has changed. Please check your
            updated assignment.
          </p>
        </div>
      )}

      {/* Dropout confirmation — inline panel, no API call until confirm */}
      {confirmDropout && (
        <Card className="mt-4 border-softred/40 bg-softred/10 p-5">
          <h2 className="font-display text-xl font-semibold text-burgundy">
            Are you sure you want to drop out?
          </h2>
          <p className="mt-2 font-body text-sm leading-relaxed text-burgundy-deep/80">
            Your dropout will start SantaProof&apos;s recovery process to
            handle your departure. Depending on the recovery plan,
            replacement assignments may activate automatically or may
            require organizer approval. Your dropout cannot simply be
            undone.
          </p>
          {dropoutError && (
            <p role="alert" className="mt-3 font-body text-sm font-bold text-softred">
              {dropoutError}
            </p>
          )}
          <div className="mt-4 flex flex-wrap gap-3">
            <Button
              variant="danger"
              disabled={dropoutBusy}
              onClick={() => void onConfirmDropout()}
            >
              {dropoutBusy ? 'Working…' : 'Confirm dropout'}
            </Button>
            <Button
              variant="outline"
              disabled={dropoutBusy}
              onClick={() => setConfirmDropout(false)}
            >
              Cancel
            </Button>
          </div>
        </Card>
      )}

      {/* Recovery outcome — safe summary only, no proposal details */}
      {dropoutResult && (
        <div className="mt-4 rounded-2xl border border-forest/40 bg-forest/10 px-5 py-4">
          <p className="font-body text-sm font-bold text-burgundy-deep">
            {DROPOUT_MESSAGES[dropoutResult.status]}
          </p>
        </div>
      )}

      {/* Reveal stage — deep burgundy Christmas scene */}
      <section className="relative mt-4 overflow-hidden rounded-3xl bg-burgundy px-6 py-14 text-center text-ivory shadow-lift sm:px-10">
        <Snowflake className="absolute left-6 top-8 h-6 w-6 text-gold/60" />
        <Snowflake className="absolute right-10 top-16 h-4 w-4 text-cream/40" />
        <Snowflake className="absolute bottom-10 left-16 h-5 w-5 text-gold/50" />
        <Tree className="absolute -bottom-4 -left-6 h-28 w-28 opacity-80" />
        <Snowman className="absolute -bottom-4 -right-6 h-28 w-28 opacity-80" />

        {!revealed ? (
          <div className="relative">
            <p className="font-body text-xs font-extrabold uppercase tracking-[0.25em] text-gold">
              {exchange.name}
            </p>
            <h1 className="mt-3 font-display text-4xl font-semibold sm:text-5xl">
              Your Christmas surprise is ready!
            </h1>
            <p className="mx-auto mt-3 max-w-md font-body text-cream/85">
              One person on your list is yours to make merry. Only you can see
              who it is.
            </p>
            <div className="mt-8 flex justify-center">
              <GiftBox className="h-28 w-28 animate-gift-pop" wrap="#FFF8E9" ribbon="#D6A85D" />
            </div>
            <Button onClick={() => void onReveal()} className="mt-8 px-8 py-3 text-base">
              Reveal My Recipient
            </Button>
            <p className="mt-4 flex items-center justify-center gap-1.5 font-body text-xs text-cream/70">
              <Padlock className="h-3.5 w-3.5" />
              Private to you — the organizer can&apos;t see this either.
            </p>
          </div>
        ) : (
          <div className="relative">
            <Sparkle className="absolute -top-2 left-1/4 h-8 w-8 text-gold" />
            <Sparkle className="absolute top-4 right-1/4 h-6 w-6 text-gold" />
            <p className="font-body text-xs font-extrabold uppercase tracking-[0.25em] text-gold">
              Your Secret Santa assignment
            </p>
            <h2 className="mt-4 font-display text-5xl font-semibold sm:text-6xl">
              {recipientName}
            </h2>
            <p className="mt-4 font-body text-cream/85">
              You&apos;re gifting {recipientName} · Draw generation{' '}
              {assignment.generation} · this stays between you and them.
            </p>
            <div className="mt-8 flex justify-center gap-6">
              <GiftBox className="h-16 w-16 animate-gift-lid" wrap="#174B36" ribbon="#D6A85D" />
              <Holly className="h-16 w-16 self-end" />
              <Bell className="h-16 w-16 self-end text-gold" />
            </div>
            <p className="mt-6 flex items-center justify-center gap-1.5 font-body text-xs text-cream/70">
              <Padlock className="h-3.5 w-3.5" />
              Private to you — the organizer can&apos;t see this either.
            </p>
          </div>
        )}
      </section>

      {/* Recipient wishlist — fetched only via the authorized endpoint */}
      {revealed && (
        <section className="mt-8">
          <h2 className="font-display text-2xl font-semibold text-burgundy">
            Their wishlist
          </h2>
          <p className="mt-1 font-body text-sm text-burgundy-deep/70">
            Gift ideas {recipientName}
            {'\u2019'}s shared — visible only because they&apos;re your
            assignment.
          </p>
          <div className="mt-4">
            {recipientWishlist === undefined ? (
              <p className="font-body text-sm text-burgundy-deep/60">
                Loading their wishlist…
              </p>
            ) : wishlistError ? (
              <Card className="p-5">
                <p className="font-body text-sm text-burgundy-deep/70">
                  Their wishlist isn&apos;t available right now — check back
                  later.
                </p>
              </Card>
            ) : recipientWishlist === null ||
              recipientWishlist.items.length === 0 ? (
              <Card className="p-5">
                <p className="font-body text-sm text-burgundy-deep/70">
                  They haven&apos;t shared a wishlist yet — a thoughtful
                  surprise it is.
                </p>
              </Card>
            ) : (
              <ul className="grid gap-3 sm:grid-cols-2">
                {recipientWishlist.items.map((item) => (
                  <li key={item.item_id}>
                    <Card className="p-4">
                      <p className="font-body text-sm font-extrabold text-burgundy">
                        {item.title}
                      </p>
                      {item.description && (
                        <p className="mt-1 font-body text-xs text-burgundy-deep/70">
                          {item.description}
                        </p>
                      )}
                      <div className="mt-2 flex flex-wrap gap-2">
                        {item.category && (
                          <span className="rounded-full bg-forest/15 px-2 py-0.5 font-body text-xs font-bold text-forest-deep">
                            {item.category}
                          </span>
                        )}
                        {item.url && (
                          <a
                            href={item.url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="font-body text-xs font-bold text-burgundy underline decoration-gold underline-offset-2"
                          >
                            Link
                          </a>
                        )}
                      </div>
                    </Card>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </section>
      )}

      {/* Gift progress — the caller's own status only; the organizer
          sees aggregates on the exchange page, never this. Hidden once
          the participant has dropped out. */}
      {!dropoutResult && (
      <section className="mt-8">
        <Card className="p-5 sm:p-6">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="font-display text-2xl font-semibold text-burgundy">
                Your gift progress
              </h2>
              <p className="mt-1 font-body text-sm text-burgundy-deep/70">
                Current status:{' '}
                <strong className="font-bold text-burgundy">
                  {giftStatusLabel(giftProgress?.status ?? giftStatus)}
                </strong>
              </p>
            </div>
            <GiftBox className="h-12 w-12" wrap="#651C24" ribbon="#D6A85D" />
          </div>
          <div className="mt-4 flex flex-col gap-3 sm:flex-row sm:items-end">
            <label className="flex-1">
              <span className="mb-1.5 block font-body text-sm font-bold text-burgundy">
                Update status
              </span>
              <select
                value={giftStatus}
                onChange={(e) => {
                  setGiftStatus(e.target.value as GiftStatus);
                  setGiftSaved(false);
                }}
                disabled={giftBusy}
                className="w-full rounded-xl border border-cream bg-ivory px-4 py-2.5 font-body text-sm text-burgundy-deep shadow-inner focus:border-gold focus:outline-none focus:ring-2 focus:ring-gold/50"
              >
                {GIFT_STATUS_OPTIONS.map((o) => (
                  <option key={o.value} value={o.value}>
                    {o.label}
                  </option>
                ))}
              </select>
            </label>
            <Button
              onClick={() => void onSaveGiftStatus()}
              disabled={
                giftBusy ||
                giftStatus === (giftProgress?.status ?? 'not_started')
              }
            >
              {giftBusy ? 'Saving…' : 'Save progress'}
            </Button>
          </div>
          {giftSaved && (
            <p className="mt-3 font-body text-sm font-bold text-forest-deep">
              Saved — your progress is up to date.
            </p>
          )}
          {giftError && (
            <p role="alert" className="mt-3 font-body text-sm font-bold text-softred">
              {giftError}
            </p>
          )}
          <p className="mt-3 flex items-center gap-1.5 font-body text-xs text-burgundy-deep/60">
            <Padlock className="h-3.5 w-3.5" />
            Only you can see and update your own gift status.
          </p>
        </Card>
      </section>
      )}

      <p className="mt-8 flex items-center justify-center gap-2 font-body text-xs text-burgundy-deep/50">
        <Padlock className="h-4 w-4 text-gold" />
        Revisiting this page re-fetches your assignment — it&apos;s never
        stored on your device.
      </p>
    </div>
  );
}

import { useCallback, useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';

import { useAuth } from '../auth';
import { ApiError } from '../api/client';
import {
  approveRecovery,
  getExchange,
  listMyExchanges,
  listParticipants,
  rejectRecovery,
  requestDropout,
  retryRecovery,
} from '../api/endpoints';
import {
  EmptyState,
  ErrorState,
  LoadingRows,
  SectionTitle,
  buttonClass,
} from '../components';
import { Alert } from '../components/auth-ui';
import { Button, Card } from '../components/ui';
import { GiftBox, Padlock, Tree } from '../components/decor';
import type {
  Exchange,
  Participant,
  PrivacyRisk,
  PurchaseDisruption,
  RecoveryResult,
  RecoveryStatus,
} from '../types';

type LoadState = 'loading' | 'ready' | 'error' | 'notfound';

const RECOVERY_STATUS_LABELS: Record<RecoveryStatus, string> = {
  success: 'Recovery complete',
  no_valid_plan: 'No valid re-draw found',
  requires_approval: 'Waiting for organizer approval',
  failed: 'Recovery failed',
};

const RECOVERY_STATUS_STYLES: Record<RecoveryStatus, string> = {
  success: 'bg-forest/15 text-forest-deep ring-forest/40',
  no_valid_plan: 'bg-gold/25 text-burgundy-deep ring-gold/60',
  requires_approval: 'bg-gold/25 text-burgundy-deep ring-gold/60',
  failed: 'bg-softred/15 text-softred ring-softred/40',
};

const RISK_LABELS: Record<PrivacyRisk, string> = {
  low: 'Low',
  medium: 'Medium',
  high: 'High',
};

const DISRUPTION_LABELS: Record<PurchaseDisruption, string> = {
  none: 'None',
  low: 'Low',
  medium: 'Medium',
  high: 'High',
};

function recoveryError(err: unknown): string {
  if (err instanceof ApiError) {
    switch (err.code) {
      case 'recovery_pending':
        return 'A recovery proposal is already waiting for the organizer — please check back soon.';
      case 'no_pending_recovery':
        return 'There is no pending recovery proposal to act on.';
      case 'stale_proposal':
        return 'That proposal is out of date — the roster changed. Ask the organizer to retry the recovery.';
      case 'no_active_generation':
        return 'This exchange has no draw yet — there is nothing to recover.';
      case 'invalid_lifecycle_transition':
        return 'Recovery is only possible after the draw has run.';
      case 'unauthorized':
        return 'You are not allowed to do that for this exchange.';
      case 'recovery_computation_error':
      case 'infeasible_draw':
        return 'The recovery could not be computed — please try again or contact the organizer.';
      case 'concurrent_modification':
        return 'The exchange changed while we were working — please refresh and try again.';
      case 'exchange_not_found':
        return 'That exchange could not be found.';
      default:
        return `Something went wrong (${err.status}). Please try again.`;
    }
  }
  return 'Something went wrong. Please try again.';
}

/** Organizer-safe summary of a recovery operation result. Never shows
 *  assignment mappings — only counts, risk levels and issue notes the
 *  API explicitly returns. */
function RecoveryResultCard({ result }: { result: RecoveryResult }) {
  return (
    <Card className="border-forest/30 p-5">
      <div className="flex flex-wrap items-center gap-3">
        <span
          className={`inline-flex items-center rounded-full px-3 py-1 font-body text-xs font-extrabold uppercase tracking-wider ring-1 ${RECOVERY_STATUS_STYLES[result.status]}`}
        >
          {RECOVERY_STATUS_LABELS[result.status]}
        </span>
        <span className="font-body text-sm font-bold text-burgundy-deep">
          Generation {result.generation}
        </span>
      </div>
      <dl className="mt-4 grid gap-3 sm:grid-cols-3">
        <div>
          <dt className="font-body text-xs font-extrabold uppercase tracking-wider text-burgundy-deep/60">
            Privacy risk
          </dt>
          <dd className="mt-0.5 font-body text-sm font-bold text-burgundy-deep">
            {RISK_LABELS[result.privacy_risk]}
          </dd>
        </div>
        <div>
          <dt className="font-body text-xs font-extrabold uppercase tracking-wider text-burgundy-deep/60">
            Purchase disruption
          </dt>
          <dd className="mt-0.5 font-body text-sm font-bold text-burgundy-deep">
            {DISRUPTION_LABELS[result.purchase_disruption]}
          </dd>
        </div>
        <div>
          <dt className="font-body text-xs font-extrabold uppercase tracking-wider text-burgundy-deep/60">
            Assignments changed
          </dt>
          <dd className="mt-0.5 font-body text-sm font-bold text-burgundy-deep">
            {result.changed_count}
          </dd>
        </div>
      </dl>
      {result.requires_organizer_approval && (
        <p className="mt-4 rounded-xl border border-gold/50 bg-gold/15 px-4 py-2.5 font-body text-sm font-semibold text-burgundy-deep">
          This recovery needs the organizer&apos;s approval before the new
          assignments take effect.
        </p>
      )}
      {result.gift_issues.length > 0 && (
        <div className="mt-4">
          <p className="font-body text-xs font-extrabold uppercase tracking-wider text-burgundy-deep/60">
            Gift notes
          </p>
          <ul className="mt-1 list-disc pl-5 font-body text-sm text-burgundy-deep/80">
            {result.gift_issues.map((issue, i) => (
              <li key={i}>{issue}</li>
            ))}
          </ul>
        </div>
      )}
      {result.privacy_exceptions.length > 0 && (
        <div className="mt-4">
          <p className="font-body text-xs font-extrabold uppercase tracking-wider text-burgundy-deep/60">
            Privacy notes
          </p>
          <ul className="mt-1 list-disc pl-5 font-body text-sm text-burgundy-deep/80">
            {result.privacy_exceptions.map((note, i) => (
              <li key={i}>{note}</li>
            ))}
          </ul>
        </div>
      )}
    </Card>
  );
}

export default function RecoveryPage() {
  const { exchangeId = '' } = useParams();
  const { getToken } = useAuth();

  const [state, setState] = useState<LoadState>('loading');
  const [exchange, setExchange] = useState<Exchange | null>(null);
  const [participants, setParticipants] = useState<Participant[]>([]);
  const [isOrganizer, setIsOrganizer] = useState(false);
  const [reloadKey, setReloadKey] = useState(0);

  const [confirmingDropout, setConfirmingDropout] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<RecoveryResult | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [retryTarget, setRetryTarget] = useState('');

  const load = useCallback(async () => {
    setState('loading');
    setError(null);
    try {
      const token = await getToken();
      if (!token) throw new ApiError(401, 'unauthenticated');
      const ex = await getExchange(token, exchangeId);
      setExchange(ex);
      const organized = await listMyExchanges(token).catch(() => []);
      setIsOrganizer(organized.some((e) => e.exchange_id === ex.exchange_id));
      const roster = await listParticipants(token, exchangeId).catch(
        () => [] as Participant[],
      );
      setParticipants(roster);
      setState('ready');
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) setState('notfound');
      else setState('error');
    }
  }, [getToken, exchangeId]);

  useEffect(() => {
    void load();
  }, [load, reloadKey]);

  const recoverable =
    exchange != null &&
    (exchange.status === 'closed' || exchange.status === 'completed') &&
    exchange.active_generation != null;

  // A participant may exist when the user isn't the organizer, or when
  // they organize AND participate. organizer_only organizers have no
  // participant record — the backend would reject anyway.
  const canParticipate =
    exchange != null &&
    (!isOrganizer || exchange.organizer_mode === 'organizer_and_participant');

  const droppedParticipants = participants.filter(
    (p) => p.participation_status === 'dropped_out',
  );

  async function run(
    key: string,
    fn: (token: string) => Promise<RecoveryResult | void>,
    successNotice?: string,
  ) {
    setBusy(key);
    setError(null);
    setNotice(null);
    try {
      const token = await getToken();
      if (!token) throw new ApiError(401, 'unauthenticated');
      const out = await fn(token);
      if (out && typeof out === 'object' && 'status' in out) {
        setResult(out as RecoveryResult);
      } else {
        setResult(null);
        if (successNotice) setNotice(successNotice);
      }
      setReloadKey((k) => k + 1);
    } catch (err) {
      setError(recoveryError(err));
    } finally {
      setBusy(null);
      setConfirmingDropout(false);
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

  return (
    <div className="mx-auto max-w-3xl space-y-8">
      <Link
        to={`/app/exchanges/${encodeURIComponent(exchangeId)}`}
        className="font-body text-sm font-bold text-burgundy-deep/70 hover:text-burgundy"
      >
        ← Back to exchange
      </Link>

      <div>
        <SectionTitle eyebrow={exchange.name} title="Dropout & recovery" />
        <p className="mt-2 font-body text-sm text-burgundy-deep/70">
          What happens when someone can&apos;t take part — and how the draw is
          re-balanced fairly.
        </p>
      </div>

      {error && <Alert tone="error">{error}</Alert>}
      {notice && <Alert tone="success">{notice}</Alert>}
      {result && <RecoveryResultCard result={result} />}

      {/* Participant: self-service dropout */}
      {canParticipate && (
        <section className="rounded-3xl border border-cream bg-ivory p-6 shadow-card sm:p-8">
          <h2 className="font-display text-xl font-semibold text-burgundy">
            Can&apos;t take part this year?
          </h2>
          <p className="mt-2 font-body text-sm leading-relaxed text-burgundy-deep/75">
            Dropping out removes you from the draw and lets everyone else be
            re-matched fairly. If someone already bought your gift, the
            recovery tries to keep changes — and gift purchases — to a
            minimum. Your assignment stays secret throughout.
          </p>
          {!recoverable ? (
            <p className="mt-4 rounded-xl border border-cream bg-cream/50 px-4 py-3 font-body text-sm text-burgundy-deep/70">
              Dropout opens once the draw has run — right now the exchange is{' '}
              {exchange.status}.
            </p>
          ) : !confirmingDropout ? (
            <Button
              variant="outline"
              className="mt-4"
              onClick={() => setConfirmingDropout(true)}
            >
              Leave this exchange
            </Button>
          ) : (
            <div className="mt-4 rounded-2xl border border-softred/40 bg-softred/10 p-5">
              <p className="font-body text-sm font-bold text-burgundy-deep">
                Are you sure? You&apos;ll be removed from the draw and your
                assignment will be re-balanced. This can&apos;t be undone from
                here.
              </p>
              <div className="mt-4 flex flex-wrap gap-3">
                <Button
                  variant="danger"
                  disabled={busy !== null}
                  onClick={() =>
                    void run('dropout', (t) => requestDropout(t, exchangeId))
                  }
                >
                  {busy === 'dropout' ? 'Working…' : 'Yes, drop out'}
                </Button>
                <Button
                  variant="outline"
                  onClick={() => setConfirmingDropout(false)}
                >
                  Keep my spot
                </Button>
              </div>
            </div>
          )}
        </section>
      )}

      {/* Organizer: approve / reject / retry */}
      {isOrganizer && recoverable && (
        <section className="rounded-3xl border border-cream bg-ivory p-6 shadow-card sm:p-8">
          <SectionTitle
            eyebrow="Organizer"
            title="Recovery approvals"
          />
          <p className="mt-2 font-body text-sm leading-relaxed text-burgundy-deep/75">
            When a participant drops out, the new draw may need your sign-off
            before it takes effect. Approving activates the re-balanced
            assignments; rejecting keeps the current draw and lets you retry
            with a fresh calculation. You&apos;ll only ever see summary
            information — never the assignment mapping.
          </p>
          <p className="mt-3 flex items-start gap-2 font-body text-xs text-burgundy-deep/60">
            <Padlock className="mt-0.5 h-4 w-4 shrink-0 text-gold" />
            Pending proposals can&apos;t be listed yet — the buttons below act
            on whatever proposal is currently awaiting approval, and the
            server validates it.
          </p>

          <div className="mt-5 flex flex-wrap gap-3">
            <Button
              disabled={busy !== null}
              onClick={() =>
                void run('approve', (t) => approveRecovery(t, exchangeId))
              }
            >
              {busy === 'approve' ? 'Approving…' : 'Approve pending recovery'}
            </Button>
            <Button
              variant="outline"
              disabled={busy !== null}
              onClick={() =>
                void run(
                  'reject',
                  (t) => rejectRecovery(t, exchangeId),
                  'Recovery proposal rejected — the current draw stays active.',
                )
              }
            >
              {busy === 'reject' ? 'Rejecting…' : 'Reject proposal'}
            </Button>
          </div>

          {droppedParticipants.length > 0 && (
            <div className="mt-6 border-t border-cream pt-5">
              <h3 className="font-body text-sm font-extrabold uppercase tracking-wider text-burgundy-deep/70">
                Retry recovery for a dropped participant
              </h3>
              <div className="mt-3 flex flex-col gap-3 sm:flex-row sm:items-end">
                <label className="flex-1">
                  <span className="mb-1.5 block font-body text-sm font-bold text-burgundy">
                    Participant
                  </span>
                  <select
                    value={retryTarget}
                    onChange={(e) => setRetryTarget(e.target.value)}
                    className="w-full rounded-xl border border-cream bg-ivory px-4 py-2.5 font-body text-sm text-burgundy-deep shadow-inner focus:border-gold focus:outline-none focus:ring-2 focus:ring-gold/50"
                  >
                    <option value="">Choose…</option>
                    {droppedParticipants.map((p) => (
                      <option key={p.participant_id} value={p.participant_id}>
                        Participant {p.participant_id.slice(-6)} (dropped{' '}
                        {new Date(p.joined_at).toLocaleDateString()})
                      </option>
                    ))}
                  </select>
                </label>
                <Button
                  variant="secondary"
                  disabled={busy !== null || !retryTarget}
                  onClick={() =>
                    void run('retry', (t) =>
                      retryRecovery(t, exchangeId, retryTarget),
                    )
                  }
                >
                  {busy === 'retry' ? 'Recomputing…' : 'Retry recovery'}
                </Button>
              </div>
            </div>
          )}
        </section>
      )}

      {!recoverable && (
        <p className="flex items-center justify-center gap-2 font-body text-xs text-burgundy-deep/50">
          <GiftBox className="h-4 w-4 text-gold" />
          Recovery becomes available after the draw runs.
          <Tree className="h-4 w-4 text-forest" />
        </p>
      )}
    </div>
  );
}

import { useCallback, useEffect, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';

import { useAuth } from '../auth';
import { ApiError } from '../api/client';
import { getExchange, joinExchange } from '../api/endpoints';
import {
  ExchangeStatusBadge,
  LoadingRows,
  buttonClass,
} from '../components';
import { formatDate, formatBudget } from '../format';
import { Alert } from '../components/auth-ui';
import { Button, Card } from '../components/ui';
import { GiftBox, Padlock } from '../components/decor';
import type { Exchange } from '../types';

/**
 * /join/:exchangeId — invitation landing page.
 *
 * Exchange details are fetched through the normal authorized endpoint:
 * the backend returns a uniform 404 to anyone who is not the organizer
 * or a JOINED participant, so invitees see a private-generic card until
 * they join. Joining is always an explicit button press — opening the
 * link never joins anyone.
 */
export default function JoinPage() {
  const { exchangeId = '' } = useParams();
  const { getToken } = useAuth();
  const navigate = useNavigate();

  const [exchange, setExchange] = useState<Exchange | null>(null);
  const [infoState, setInfoState] = useState<'loading' | 'ready' | 'limited'>(
    'loading',
  );
  const [busy, setBusy] = useState(false);
  const [joinError, setJoinError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setInfoState('loading');
    try {
      const token = await getToken();
      if (!token) throw new ApiError(401, 'unauthenticated');
      const ex = await getExchange(token, exchangeId);
      setExchange(ex);
      setInfoState('ready');
    } catch {
      // 403/404 both mean "details are private until you join" — the
      // backend deliberately does not reveal which.
      setExchange(null);
      setInfoState('limited');
    }
  }, [getToken, exchangeId]);

  useEffect(() => {
    void load();
  }, [load]);

  async function onJoin() {
    setBusy(true);
    setJoinError(null);
    try {
      const token = await getToken();
      if (!token) throw new ApiError(401, 'unauthenticated');
      await joinExchange(token, exchangeId);
      navigate(`/app/exchanges/${encodeURIComponent(exchangeId)}`, {
        replace: true,
      });
    } catch (err) {
      if (err instanceof ApiError && err.code === 'duplicate_participation') {
        // Already a participant — the exchange detail page is the right place.
        navigate(`/app/exchanges/${encodeURIComponent(exchangeId)}`, {
          replace: true,
        });
        return;
      }
      setJoinError(joinErrorMessage(err));
      setBusy(false);
    }
  }

  if (infoState === 'loading') {
    return (
      <div className="space-y-6">
        <LoadingRows count={2} />
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-2xl space-y-6">
      <div className="text-center">
        <GiftBox className="mx-auto h-12 w-12 animate-gift-pop" wrap="#651C24" ribbon="#D6A85D" />
        <h1 className="mt-4 font-display text-3xl font-semibold text-burgundy">
          You&apos;ve been invited! 🎄
        </h1>
        <p className="mt-2 font-body text-burgundy-deep/70">
          Someone invited you to join their Secret Santa exchange.
        </p>
      </div>

      <Card className="p-6 sm:p-8">
        {infoState === 'ready' && exchange ? (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center gap-3">
              <h2 className="font-display text-2xl font-semibold text-burgundy">
                {exchange.name}
              </h2>
              <ExchangeStatusBadge status={exchange.status} />
            </div>
            <dl className="grid gap-3 sm:grid-cols-3">
              <div>
                <dt className="font-body text-xs font-extrabold uppercase tracking-wider text-burgundy-deep/60">
                  Exchange date
                </dt>
                <dd className="mt-1 font-body font-bold text-burgundy-deep">
                  {formatDate(exchange.exchange_date)}
                </dd>
              </div>
              <div>
                <dt className="font-body text-xs font-extrabold uppercase tracking-wider text-burgundy-deep/60">
                  Budget
                </dt>
                <dd className="mt-1 font-body font-bold text-burgundy-deep">
                  {formatBudget(exchange)}
                </dd>
              </div>
              <div>
                <dt className="font-body text-xs font-extrabold uppercase tracking-wider text-burgundy-deep/60">
                  Exchange ID
                </dt>
                <dd className="mt-1 font-mono text-sm text-burgundy-deep">
                  {exchange.exchange_id}
                </dd>
              </div>
            </dl>
          </div>
        ) : (
          <div className="space-y-3">
            <p className="font-body text-sm text-burgundy-deep/80">
              Exchange details are private until you join — the organizer
              keeps the name, date and budget between participants.
            </p>
            <p className="font-body text-sm text-burgundy-deep/80">
              Exchange ID:{' '}
              <code className="rounded bg-cream px-1.5 py-0.5 font-mono text-xs">
                {exchangeId}
              </code>
            </p>
          </div>
        )}

        {joinError && <Alert tone="error">{joinError}</Alert>}

        <div className="mt-6 flex flex-col gap-3 sm:flex-row">
          <Button onClick={() => void onJoin()} disabled={busy} className="flex-1">
            {busy ? 'Joining…' : 'Join exchange'}
          </Button>
          <Link
            to="/app"
            className={buttonClass('outline', 'px-6 py-2.5 text-center')}
          >
            Not now
          </Link>
        </div>

        <p className="mt-4 flex items-center justify-center gap-2 font-body text-xs text-burgundy-deep/60">
          <Padlock className="h-4 w-4 text-gold" />
          You&apos;ll only ever see your own assignment — never anyone
          else&apos;s.
        </p>
      </Card>
    </div>
  );
}

function joinErrorMessage(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.status === 0 || err.code === 'network_error') {
      return 'Network problem — check your connection and try again.';
    }
    switch (err.code) {
      case 'exchange_not_accepting_participants':
        return 'This exchange is closed to new participants.';
      case 'unauthorized':
        return 'The organizer of an organize-only exchange cannot join it.';
      case 'exchange_not_found':
      case 'not_found':
        return 'This invitation link is invalid or the exchange no longer exists.';
      case 'user_not_found':
        return 'Your account is not fully set up yet — finish provisioning first.';
      default:
        return `We couldn't join the exchange (${err.status}). Please try again.`;
    }
  }
  return 'Something went wrong. Please try again.';
}

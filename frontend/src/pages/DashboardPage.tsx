import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { Link, useNavigate } from 'react-router-dom';

import { useAuth } from '../auth';
import { ApiError } from '../api/client';
import { joinExchange, listMyExchanges } from '../api/endpoints';
import {
  EmptyState,
  ErrorState,
  ExchangeCard,
  LoadingRows,
  SectionTitle,
  buttonClass,
} from '../components';
import { GiftBox, Padlock, Sparkle } from '../components/decor';
import type { Exchange } from '../types';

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
  const [exchanges, setExchanges] = useState<Exchange[]>([]);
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
      setExchanges(await listMyExchanges(token));
      setState('ready');
    } catch {
      setState('error');
    }
  }, [getToken]);

  useEffect(() => {
    void load();
  }, [load, reloadKey]);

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

      {/* Organized exchanges */}
      {state === 'loading' && <LoadingRows />}
      {state === 'error' && (
        <ErrorState
          message="We couldn't load your exchanges."
          onRetry={() => setReloadKey((k) => k + 1)}
        />
      )}
      {state === 'ready' && exchanges.length === 0 && (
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
      {state === 'ready' && exchanges.length > 0 && (
        <ul className="grid gap-5 sm:grid-cols-2">
          {exchanges.map((ex) => (
            <li key={ex.exchange_id}>
              <ExchangeCard exchange={ex} role="organizer" />
            </li>
          ))}
        </ul>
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
              Enter the exchange ID your organizer shared with you. You can
              only join while the exchange is open — and once you join, the
              exchange appears whenever you open its link.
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

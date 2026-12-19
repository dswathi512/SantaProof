import { useCallback, useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';

import { useAuth } from '../auth';
import { ApiError } from '../api/client';
import {
  getAssignedWishlist,
  getExchange,
  getMyAssignment,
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
import type { Exchange, MyAssignment, Wishlist } from '../types';

type LoadState = 'loading' | 'ready' | 'error' | 'notfound' | 'unavailable';

/** Anonymized participant label — the API intentionally exposes only a
 *  participant_id, never a name or user id. */
function recipientLabel(participantId: string): string {
  return `Participant ••${participantId.slice(-4).toUpperCase()}`;
}

export default function AssignmentPage() {
  const { exchangeId = '' } = useParams();
  const { getToken } = useAuth();

  const [state, setState] = useState<LoadState>('loading');
  const [exchange, setExchange] = useState<Exchange | null>(null);
  const [assignment, setAssignment] = useState<MyAssignment | null>(null);
  const [notDrawn, setNotDrawn] = useState(false);
  const [reloadKey, setReloadKey] = useState(0);

  const [revealed, setRevealed] = useState(false);
  const [recipientWishlist, setRecipientWishlist] =
    useState<Wishlist | null | undefined>(undefined); // undefined = not fetched
  const [wishlistError, setWishlistError] = useState(false);

  const load = useCallback(async () => {
    setState('loading');
    setRevealed(false);
    setRecipientWishlist(undefined);
    setWishlistError(false);
    try {
      const token = await getToken();
      if (!token) throw new ApiError(401, 'unauthenticated');
      const [ex, mine] = await Promise.all([
        getExchange(token, exchangeId),
        getMyAssignment(token, exchangeId),
      ]);
      setExchange(ex);
      if (mine === null) {
        // No assignment: either the draw hasn't run, or the caller has
        // none (dropped/removed/inconsistent generation).
        setNotDrawn(ex.status === 'draft' || ex.status === 'open');
        setState('unavailable');
        return;
      }
      setAssignment(mine);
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

  return (
    <div className="mx-auto max-w-2xl">
      <Link
        to={`/app/exchanges/${encodeURIComponent(exchangeId)}`}
        className="font-body text-sm font-bold text-cream/80 hover:text-ivory"
      >
        ← Back to exchange
      </Link>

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
              You&apos;ve got someone special!
            </p>
            <h2 className="mt-4 font-display text-5xl font-semibold sm:text-6xl">
              {recipientLabel(assignment.recipient_participant_id)}
            </h2>
            <p className="mt-4 font-body text-cream/85">
              Draw generation {assignment.generation} · this stays between you
              and them.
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
            Gift ideas {recipientLabel(assignment.recipient_participant_id)}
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

      <p className="mt-8 flex items-center justify-center gap-2 font-body text-xs text-burgundy-deep/50">
        <Padlock className="h-4 w-4 text-gold" />
        Revisiting this page re-fetches your assignment — it&apos;s never
        stored on your device.
      </p>
    </div>
  );
}

import { useNavigate } from 'react-router-dom';

import { useAuth } from '../auth';
import { GiftBox, OrnamentRow, Snowflake, Tree } from '../components/decor';
import { Button, Eyebrow } from '../components/ui';

/**
 * Protected application shell. Phase 8A provides the auth-gated frame;
 * exchange management (dashboard cards, create flow, participants,
 * wishlists, assignments, recovery) lands in Phase 8B.
 */
export default function AppPage() {
  const { profile, user, signOut } = useAuth();
  const navigate = useNavigate();

  async function onSignOut() {
    await signOut();
    navigate('/', { replace: true });
  }

  return (
    <div className="min-h-screen bg-cream">
      <header className="border-b border-gold/30 bg-burgundy shadow-card">
        <div className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-4 py-3 sm:px-6">
          <a
            href="/app"
            className="flex items-center gap-2.5 font-display text-xl font-semibold text-ivory"
          >
            <span className="grid h-9 w-9 place-items-center rounded-xl bg-ivory/15 ring-1 ring-gold/60">
              <GiftBox className="h-6 w-6" wrap="#FFF8E9" ribbon="#D6A85D" />
            </span>
            SantaProof
          </a>
          <div className="flex items-center gap-4">
            <span className="hidden font-body text-sm font-bold text-cream/90 sm:block">
              {profile?.display_name ?? user?.username}
            </span>
            <Button variant="ghost" onClick={() => void onSignOut()}>
              Sign out
            </Button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-6xl px-4 py-12 sm:px-6">
        <div className="relative overflow-hidden rounded-3xl border border-cream bg-ivory p-8 shadow-card sm:p-12">
          <OrnamentRow className="pointer-events-none absolute inset-x-0 top-0 h-12 opacity-60" count={8} />
          <div className="relative">
            <Eyebrow>Your Christmas celebrations</Eyebrow>
            <h1 className="mt-2 font-display text-3xl font-semibold text-burgundy sm:text-4xl">
              Welcome, {profile?.display_name ?? 'friend'}!
            </h1>
            <p className="mt-3 max-w-xl font-body text-lg text-burgundy-deep/75">
              All your Secret Santa exchanges, together in one place.
            </p>

            <div className="mt-10 grid gap-6 sm:grid-cols-2">
              <div className="rounded-2xl border border-gold/40 bg-cream/60 p-6">
                <Snowflake className="h-8 w-8 text-gold" />
                <h2 className="mt-3 font-display text-xl font-semibold text-burgundy">
                  Exchanges
                </h2>
                <p className="mt-2 font-body text-sm text-burgundy-deep/70">
                  Creating, joining and managing exchanges arrives in the
                  next phase — your account and sign-in are ready.
                </p>
              </div>
              <div className="rounded-2xl border border-gold/40 bg-cream/60 p-6">
                <Tree className="h-12 w-12" />
                <h2 className="mt-3 font-display text-xl font-semibold text-burgundy">
                  Your assignments
                </h2>
                <p className="mt-2 font-body text-sm text-burgundy-deep/70">
                  Wishlists, draws and secret assignments will live here —
                  visible only to you.
                </p>
              </div>
            </div>

            <p className="mt-8 font-body text-xs text-burgundy-deep/50">
              Signed in as {profile?.email ?? user?.username}
              {profile && !profile.email_verified && (
                <span className="ml-2 rounded-full bg-gold/20 px-2 py-0.5 text-gold">
                  email unverified
                </span>
              )}
            </p>
          </div>
        </div>
      </main>
    </div>
  );
}

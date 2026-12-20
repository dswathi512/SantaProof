import { Link, Outlet, useNavigate } from 'react-router-dom';

import { useAuth } from '../auth';
import { GiftBox } from '../components';
import { Button } from '../components/ui';

/**
 * Protected application shell — header + nested routes. Phase 8B adds
 * the exchange management screens under /app.
 */
export default function AppPage() {
  const { profile, signOut } = useAuth();
  const navigate = useNavigate();

  async function onSignOut() {
    await signOut();
    navigate('/', { replace: true });
  }

  return (
    <div className="flex min-h-screen flex-col bg-cream">
      <header className="border-b border-gold/30 bg-burgundy shadow-card">
        <div className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-4 py-3 sm:px-6">
          <Link
            to="/app"
            className="flex items-center gap-2.5 font-display text-xl font-semibold text-ivory"
          >
            <span className="grid h-9 w-9 place-items-center rounded-xl bg-ivory/15 ring-1 ring-gold/60">
              <GiftBox className="h-6 w-6" wrap="#FFF8E9" ribbon="#D6A85D" />
            </span>
            SantaProof
          </Link>
          <div className="flex items-center gap-4">
            <span className="hidden font-body text-sm font-bold text-cream/90 sm:block">
              {profile?.display_name?.trim() || 'Your account'}
            </span>
            <Button variant="ghost" onClick={() => void onSignOut()}>
              Sign out
            </Button>
          </div>
        </div>
      </header>

      <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-10 sm:px-6">
        <Outlet />
      </main>

      <footer className="border-t border-gold/20 bg-burgundy-dark py-6 text-center">
        <p className="font-body text-xs text-cream/60">
          © {new Date().getFullYear()} SantaProof — assignments stay secret,
          even from the organizer.
        </p>
      </footer>
    </div>
  );
}

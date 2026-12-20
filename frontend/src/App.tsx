import { BrowserRouter, Link, Navigate, Route, Routes, useLocation } from 'react-router-dom';
import type { ReactNode } from 'react';

import { AuthProvider, useAuth } from './auth';
import { GiftBox } from './components/decor';
import AppPage from './pages/AppPage';
import AssignmentPage from './pages/AssignmentPage';
import CreateExchangePage from './pages/CreateExchangePage';
import DashboardPage from './pages/DashboardPage';
import ExchangeDetailPage from './pages/ExchangeDetailPage';
import JoinPage from './pages/JoinPage';
import RecoveryPage from './pages/RecoveryPage';
import WishlistPage from './pages/WishlistPage';
import LandingPage from './pages/LandingPage';
import SignInPage from './pages/SignInPage';
import SignUpPage from './pages/SignUpPage';
import WelcomePage from './pages/WelcomePage';

function LoadingSplash() {
  return (
    <div className="flex min-h-screen flex-col items-center justify-center gap-4 bg-cream">
      <GiftBox className="h-14 w-14 animate-gift-pop" wrap="#651C24" ribbon="#D6A85D" />
      <p className="font-display text-lg font-semibold text-burgundy">
        Unwrapping your Christmas…
      </p>
    </div>
  );
}

/** Signed-in users only; unprovisioned subjects go to /welcome. */
function RequireAuth({ children }: { children: ReactNode }) {
  const { status, profileState } = useAuth();
  const location = useLocation();

  if (status === 'loading') {
    return <LoadingSplash />;
  }
  if (status === 'anonymous') {
    return (
      <Navigate
        to="/sign-in"
        replace
        state={{ from: location.pathname + location.search }}
      />
    );
  }
  // Authenticated: wait for the profile probe before deciding.
  if (profileState === 'loading' || profileState === 'unknown') {
    return <LoadingSplash />;
  }
  if (profileState === 'unprovisioned') {
    return <Navigate to="/welcome" replace />;
  }
  if (profileState === 'error') {
    return (
      <div className="flex min-h-screen flex-col items-center justify-center gap-4 bg-cream px-6 text-center">
        <h1 className="font-display text-2xl font-semibold text-burgundy">
          We couldn&apos;t reach your account
        </h1>
        <p className="max-w-md font-body text-burgundy-deep/75">
          The API did not respond as expected. Check your connection and try
          again.
        </p>
        <Link to="/" className="font-body text-sm font-bold text-burgundy underline">
          Back to home
        </Link>
      </div>
    );
  }
  return <>{children}</>;
}

/** /welcome is for authenticated-but-unprovisioned users only. */
function WelcomeRoute() {
  const { status, profileState } = useAuth();
  if (status === 'loading') {
    return <LoadingSplash />;
  }
  if (status === 'anonymous') {
    return <Navigate to="/sign-in" replace />;
  }
  if (profileState === 'loading' || profileState === 'unknown') {
    return <LoadingSplash />;
  }
  if (profileState === 'ready') {
    return <Navigate to="/app" replace />;
  }
  if (profileState === 'error') {
    return <Navigate to="/app" replace />;
  }
  return <WelcomePage />;
}

/** Signed-out visitors get bounced to the app when already authed. */
function GuestOnly({ children }: { children: ReactNode }) {
  const { status, profileState } = useAuth();
  if (status === 'loading' || profileState === 'loading') {
    return <LoadingSplash />;
  }
  if (status === 'authenticated') {
    return (
      <Navigate
        to={profileState === 'unprovisioned' ? '/welcome' : '/app'}
        replace
      />
    );
  }
  return <>{children}</>;
}

export default function App() {
  return (
    <AuthProvider>
      <BrowserRouter>
        <Routes>
          <Route path="/" element={<LandingPage />} />
          <Route
            path="/sign-in"
            element={
              <GuestOnly>
                <SignInPage />
              </GuestOnly>
            }
          />
          <Route
            path="/sign-up"
            element={
              <GuestOnly>
                <SignUpPage />
              </GuestOnly>
            }
          />
          <Route path="/welcome" element={<WelcomeRoute />} />
          <Route
            path="/join/:exchangeId"
            element={
              <RequireAuth>
                <JoinPage />
              </RequireAuth>
            }
          />
          <Route
            path="/app"
            element={
              <RequireAuth>
                <AppPage />
              </RequireAuth>
            }
          >
            <Route index element={<DashboardPage />} />
            <Route path="exchanges/new" element={<CreateExchangePage />} />
            <Route path="exchanges/:exchangeId" element={<ExchangeDetailPage />} />
            <Route
              path="exchanges/:exchangeId/wishlist"
              element={<WishlistPage />}
            />
            <Route
              path="exchanges/:exchangeId/reveal"
              element={<AssignmentPage />}
            />
            <Route
              path="exchanges/:exchangeId/recovery"
              element={<RecoveryPage />}
            />
          </Route>
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </BrowserRouter>
    </AuthProvider>
  );
}

import { useState, type FormEvent } from 'react';
import { Link, useNavigate } from 'react-router-dom';

import { useAuth } from '../auth';
import { ApiError } from '../api/client';
import { createExchange } from '../api/endpoints';
import { Alert, FormField } from '../components/auth-ui';
import { Button, Card, buttonClass } from '../components';
import type { OrganizerParticipationMode } from '../types';

const MODE_OPTIONS: {
  value: OrganizerParticipationMode;
  title: string;
  description: string;
}[] = [
  {
    value: 'organizer_only',
    title: 'Organize only',
    description:
      'You manage the exchange — inviting, roster and the draw — without receiving a gift assignment yourself.',
  },
  {
    value: 'organizer_and_participant',
    title: 'Organize & participate',
    description:
      'You also join as a regular participant and receive your own secret assignment.',
  },
];

export default function CreateExchangePage() {
  const { getToken } = useAuth();
  const navigate = useNavigate();
  const [name, setName] = useState('');
  const [budget, setBudget] = useState('');
  const [currency, setCurrency] = useState('USD');
  const [exchangeDate, setExchangeDate] = useState('');
  const [mode, setMode] = useState<OrganizerParticipationMode>('organizer_only');
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  function validate(): boolean {
    const next: Record<string, string> = {};
    if (!name.trim()) next.name = 'Exchange name is required.';
    const amount = Number(budget);
    if (budget.trim() === '' || !Number.isFinite(amount) || amount <= 0) {
      next.budget = 'Enter a budget greater than zero.';
    }
    if (!/^[A-Za-z]{3}$/.test(currency.trim())) {
      next.currency = 'Use a 3-letter currency code (e.g. USD).';
    }
    if (!exchangeDate) {
      next.exchangeDate = 'Pick an exchange date.';
    }
    setErrors(next);
    return Object.keys(next).length === 0;
  }

  async function onSubmit(ev: FormEvent) {
    ev.preventDefault();
    setSubmitError(null);
    if (!validate()) return;
    setBusy(true);
    try {
      const token = await getToken();
      if (!token) throw new ApiError(401, 'unauthenticated');
      const exchange = await createExchange(token, {
        name: name.trim(),
        budget_amount: Number(budget),
        currency: currency.trim().toUpperCase(),
        exchange_date: exchangeDate,
        organizer_mode: mode,
      });
      navigate(`/app/exchanges/${encodeURIComponent(exchange.exchange_id)}`, {
        replace: true,
      });
    } catch (err) {
      setSubmitError(
        err instanceof ApiError
          ? `We couldn't create the exchange (${err.status}). Please try again.`
          : 'Something went wrong. Please try again.',
      );
      setBusy(false);
    }
  }

  return (
    <div className="mx-auto max-w-2xl">
      <Link
        to="/app"
        className="font-body text-sm font-bold text-burgundy-deep/70 hover:text-burgundy"
      >
        ← Back to your exchanges
      </Link>
      <h1 className="mt-3 font-display text-4xl font-semibold text-burgundy">
        Let&apos;s plan something magical.
      </h1>
      <p className="mt-2 font-body text-burgundy-deep/70">
        Set the basics — you can refine name, budget, currency and date later
        while the exchange is still open.
      </p>

      <Card className="mt-8 p-6 sm:p-8">
        <form onSubmit={onSubmit} noValidate className="space-y-6">
          <FormField
            id="ex-name"
            label="Exchange name"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Family Christmas 2025"
            error={errors.name}
            required
          />

          <div className="grid gap-4 sm:grid-cols-3">
            <FormField
              id="ex-budget"
              label="Budget"
              type="number"
              min="0"
              step="0.01"
              value={budget}
              onChange={(e) => setBudget(e.target.value)}
              placeholder="50"
              error={errors.budget}
              required
            />
            <FormField
              id="ex-currency"
              label="Currency"
              value={currency}
              onChange={(e) => setCurrency(e.target.value.toUpperCase())}
              placeholder="USD"
              maxLength={3}
              error={errors.currency}
              required
            />
            <FormField
              id="ex-date"
              label="Exchange date"
              type="date"
              value={exchangeDate}
              onChange={(e) => setExchangeDate(e.target.value)}
              error={errors.exchangeDate}
              required
            />
          </div>

          <fieldset>
            <legend className="font-body text-sm font-extrabold uppercase tracking-wider text-burgundy-deep/70">
              Your role
            </legend>
            <div className="mt-3 grid gap-3 sm:grid-cols-2">
              {MODE_OPTIONS.map((opt) => (
                <label
                  key={opt.value}
                  className={`flex cursor-pointer flex-col gap-1.5 rounded-2xl border-2 p-4 transition-colors ${
                    mode === opt.value
                      ? 'border-forest bg-forest/10 ring-2 ring-forest/40'
                      : 'border-cream bg-ivory hover:border-gold/60'
                  }`}
                >
                  <span className="flex items-center gap-2.5">
                    <input
                      type="radio"
                      name="organizer_mode"
                      value={opt.value}
                      checked={mode === opt.value}
                      onChange={() => setMode(opt.value)}
                      className="h-4 w-4 accent-forest"
                    />
                    <span className="font-body text-sm font-extrabold text-burgundy">
                      {opt.title}
                    </span>
                  </span>
                  <span className="pl-6 font-body text-xs text-burgundy-deep/70">
                    {opt.description}
                  </span>
                </label>
              ))}
            </div>
            <p className="mt-2 font-body text-xs text-burgundy-deep/60">
              Either way, you&apos;ll never see the complete assignment
              mapping — that stays secret by design.
            </p>
          </fieldset>

          {submitError && <Alert tone="error">{submitError}</Alert>}

          <div className="flex flex-col gap-3 sm:flex-row sm:justify-end">
            <Link to="/app" className={buttonClass('outline', 'px-5')}>
              Cancel
            </Link>
            <Button type="submit" disabled={busy}>
              {busy ? 'Creating…' : 'Create Exchange'}
            </Button>
          </div>
        </form>
      </Card>
    </div>
  );
}

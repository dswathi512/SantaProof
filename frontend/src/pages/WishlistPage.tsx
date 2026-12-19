import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { Link, useParams } from 'react-router-dom';

import { useAuth } from '../auth';
import { ApiError } from '../api/client';
import {
  deleteMyWishlist,
  getExchange,
  getMyWishlist,
  putMyWishlist,
  type WishlistItemInput,
} from '../api/endpoints';
import {
  EmptyState,
  ErrorState,
  LoadingRows,
  SectionTitle,
  buttonClass,
} from '../components';
import { Alert, FormField } from '../components/auth-ui';
import { Button, Card } from '../components/ui';
import { Bell, GiftBox, Padlock } from '../components/decor';
import type { Exchange, Wishlist, WishlistItem } from '../types';

type LoadState = 'loading' | 'ready' | 'error' | 'forbidden' | 'notfound';

/** Client-generated item ids — the backend model requires item_id but
 *  offers no id-generation endpoint. */
function newItemId(): string {
  return `itm-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
}

interface ItemFormState {
  item_id: string | null; // null = adding new
  title: string;
  description: string;
  category: string;
  url: string;
  estimated_price: string;
}

const EMPTY_FORM: ItemFormState = {
  item_id: null,
  title: '',
  description: '',
  category: '',
  url: '',
  estimated_price: '',
};

function toInput(item: WishlistItem): WishlistItemInput {
  return {
    item_id: item.item_id,
    title: item.title,
    description: item.description,
    category: item.category,
    url: item.url,
    estimated_price: item.estimated_price,
  };
}

function formToInput(form: ItemFormState): WishlistItemInput {
  const price = form.estimated_price.trim();
  return {
    item_id: form.item_id ?? newItemId(),
    title: form.title.trim(),
    description: form.description.trim() || null,
    category: form.category.trim() || null,
    url: form.url.trim() || null,
    estimated_price: price === '' ? null : Number(price),
  };
}

export default function WishlistPage() {
  const { exchangeId = '' } = useParams();
  const { getToken } = useAuth();

  const [state, setState] = useState<LoadState>('loading');
  const [exchange, setExchange] = useState<Exchange | null>(null);
  const [wishlist, setWishlist] = useState<Wishlist | null>(null);
  const [reloadKey, setReloadKey] = useState(0);

  const [form, setForm] = useState<ItemFormState | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [pageError, setPageError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setState('loading');
    setPageError(null);
    try {
      const token = await getToken();
      if (!token) throw new ApiError(401, 'unauthenticated');
      const [ex, wl] = await Promise.all([
        getExchange(token, exchangeId),
        getMyWishlist(token, exchangeId),
      ]);
      setExchange(ex);
      setWishlist(wl);
      setState('ready');
    } catch (err) {
      if (err instanceof ApiError) {
        if (err.status === 404) setState('notfound');
        else if (err.status === 403) setState('forbidden');
        else setState('error');
      } else {
        setState('error');
      }
    }
  }, [getToken, exchangeId]);

  useEffect(() => {
    void load();
  }, [load, reloadKey]);

  const editable =
    exchange?.status === 'draft' || exchange?.status === 'open';

  async function saveItems(items: WishlistItemInput[]) {
    const token = await getToken();
    if (!token) throw new ApiError(401, 'unauthenticated');
    const updated = await putMyWishlist(token, exchangeId, items);
    setWishlist(updated);
  }

  function validateForm(): string | null {
    if (!form) return 'Form is not open.';
    if (!form.title.trim()) return 'Item title is required.';
    const price = form.estimated_price.trim();
    if (price !== '' && (!Number.isFinite(Number(price)) || Number(price) < 0)) {
      return 'Estimated price must be a non-negative number.';
    }
    if (form.url.trim() !== '' && !/^https?:\/\//i.test(form.url.trim())) {
      return 'Product link must start with http:// or https://.';
    }
    return null;
  }

  async function onSubmitForm(ev: FormEvent) {
    ev.preventDefault();
    const problem = validateForm();
    if (problem) {
      setFormError(problem);
      return;
    }
    if (!form) return;
    setBusy(true);
    setFormError(null);
    setPageError(null);
    try {
      const current = wishlist?.items ?? [];
      const input = formToInput(form);
      const next = form.item_id
        ? current.map((it) => (it.item_id === form.item_id ? input : it))
        : [...current.map(toInput), input];
      await saveItems(next);
      setForm(null);
    } catch (err) {
      setFormError(
        err instanceof ApiError && err.status === 400
          ? 'The item details were rejected — check the fields and try again.'
          : 'We could not save your wishlist. Please try again.',
      );
    } finally {
      setBusy(false);
    }
  }

  async function onDeleteItem(item: WishlistItem) {
    setBusy(true);
    setPageError(null);
    try {
      await saveItems(
        (wishlist?.items ?? []).filter((it) => it.item_id !== item.item_id).map(toInput),
      );
    } catch {
      setPageError('We could not update your wishlist. Please try again.');
    } finally {
      setBusy(false);
    }
  }

  async function onClearWishlist() {
    if (!window.confirm('Remove every item from your wishlist?')) return;
    setBusy(true);
    setPageError(null);
    try {
      const token = await getToken();
      if (!token) throw new ApiError(401, 'unauthenticated');
      await deleteMyWishlist(token, exchangeId);
      setWishlist(null);
    } catch (err) {
      setPageError(
        err instanceof ApiError && err.status === 404
          ? 'There was no wishlist to remove.'
          : 'We could not clear your wishlist. Please try again.',
      );
    } finally {
      setBusy(false);
    }
  }

  function openAdd() {
    setForm(EMPTY_FORM);
    setFormError(null);
  }

  function openEdit(item: WishlistItem) {
    setForm({
      item_id: item.item_id,
      title: item.title,
      description: item.description ?? '',
      category: item.category ?? '',
      url: item.url ?? '',
      estimated_price:
        item.estimated_price == null ? '' : String(item.estimated_price),
    });
    setFormError(null);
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
  if (state === 'forbidden') {
    return (
      <EmptyState
        icon="gift"
        title="Wishlists are for participants."
        body="You organize this exchange but don't take part in the draw — there's no wishlist to manage here."
        action={
          <Link
            to={`/app/exchanges/${encodeURIComponent(exchangeId)}`}
            className={buttonClass('secondary', 'px-6')}
          >
            Back to exchange
          </Link>
        }
      />
    );
  }
  if (state === 'error' || !exchange) {
    return (
      <ErrorState
        message="We couldn't load your wishlist."
        onRetry={() => setReloadKey((k) => k + 1)}
      />
    );
  }

  const items = wishlist?.items ?? [];

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <Link
        to={`/app/exchanges/${encodeURIComponent(exchangeId)}`}
        className="font-body text-sm font-bold text-burgundy-deep/70 hover:text-burgundy"
      >
        ← Back to exchange
      </Link>

      <div>
        <SectionTitle
          eyebrow={exchange.name}
          title="Your wishlist"
        />
        <p className="mt-2 font-body text-sm text-burgundy-deep/70">
          Share the gifts you&apos;d love — only your assigned gift-giver can
          see this list.
        </p>
      </div>

      {!editable && (
        <Alert tone="info">
          Wishlists are read-only now — they lock once the draw has run.
        </Alert>
      )}
      {pageError && <Alert tone="error">{pageError}</Alert>}

      {items.length === 0 && !form ? (
        <EmptyState
          icon="gift"
          title="Your wishlist is empty."
          body="Add a few gift ideas so your secret Santa knows what to look for."
          action={
            editable ? (
              <Button onClick={openAdd}>Add your first item</Button>
            ) : undefined
          }
        />
      ) : (
        <ul className="grid gap-4 sm:grid-cols-2">
          {items.map((item) => (
            <li key={item.item_id}>
              <Card className="flex h-full flex-col p-5">
                <div className="flex items-start justify-between gap-2">
                  <h3 className="font-body text-base font-extrabold text-burgundy">
                    {item.title}
                  </h3>
                  <GiftBox className="h-8 w-8 shrink-0" wrap="#174B36" ribbon="#D6A85D" />
                </div>
                {item.description && (
                  <p className="mt-2 font-body text-sm text-burgundy-deep/75">
                    {item.description}
                  </p>
                )}
                <div className="mt-auto flex flex-wrap items-center gap-2 pt-4">
                  {item.category && (
                    <span className="rounded-full bg-forest/15 px-2.5 py-0.5 font-body text-xs font-bold text-forest-deep">
                      {item.category}
                    </span>
                  )}
                  {item.estimated_price != null && (
                    <span className="rounded-full bg-gold/20 px-2.5 py-0.5 font-body text-xs font-bold text-burgundy-deep">
                      ~{item.estimated_price} {exchange.currency}
                    </span>
                  )}
                  {item.url && (
                    <a
                      href={item.url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="font-body text-xs font-bold text-burgundy underline decoration-gold underline-offset-2 hover:text-burgundy-deep"
                    >
                      View link
                    </a>
                  )}
                </div>
                {editable && (
                  <div className="mt-3 flex gap-3 border-t border-cream pt-3">
                    <button
                      type="button"
                      onClick={() => openEdit(item)}
                      className="font-body text-xs font-bold text-forest-deep hover:underline"
                    >
                      Edit
                    </button>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void onDeleteItem(item)}
                      className="font-body text-xs font-bold text-softred hover:underline disabled:opacity-50"
                    >
                      Remove
                    </button>
                  </div>
                )}
              </Card>
            </li>
          ))}
        </ul>
      )}

      {items.length > 0 && editable && !form && (
        <div className="flex flex-wrap gap-3">
          <Button variant="secondary" onClick={openAdd}>
            Add item
          </Button>
          <Button variant="outline" disabled={busy} onClick={() => void onClearWishlist()}>
            Clear wishlist
          </Button>
        </div>
      )}

      {form && (
        <Card className="p-6">
          <h3 className="font-display text-xl font-semibold text-burgundy">
            {form.item_id ? 'Edit item' : 'Add a wishlist item'}
          </h3>
          <form onSubmit={onSubmitForm} noValidate className="mt-4 space-y-4">
            <FormField
              id="wl-title"
              label="Item title"
              value={form.title}
              onChange={(e) => setForm({ ...form, title: e.target.value })}
              placeholder="Noise-cancelling headphones"
              required
            />
            <FormField
              id="wl-description"
              label="Description (optional)"
              value={form.description}
              onChange={(e) => setForm({ ...form, description: e.target.value })}
              placeholder="Any colour, size M"
            />
            <div className="grid gap-4 sm:grid-cols-3">
              <FormField
                id="wl-category"
                label="Category (optional)"
                value={form.category}
                onChange={(e) => setForm({ ...form, category: e.target.value })}
                placeholder="Tech"
              />
              <FormField
                id="wl-price"
                label={`Est. price (optional, ${exchange.currency})`}
                type="number"
                min="0"
                step="0.01"
                value={form.estimated_price}
                onChange={(e) =>
                  setForm({ ...form, estimated_price: e.target.value })
                }
                placeholder="40"
              />
              <FormField
                id="wl-url"
                label="Product link (optional)"
                type="url"
                value={form.url}
                onChange={(e) => setForm({ ...form, url: e.target.value })}
                placeholder="https://…"
              />
            </div>
            {formError && <Alert tone="error">{formError}</Alert>}
            <div className="flex gap-3">
              <Button type="submit" disabled={busy}>
                {busy ? 'Saving…' : form.item_id ? 'Save changes' : 'Add item'}
              </Button>
              <Button
                variant="outline"
                type="button"
                onClick={() => setForm(null)}
              >
                Cancel
              </Button>
            </div>
          </form>
        </Card>
      )}

      <p className="flex items-center justify-center gap-2 font-body text-xs text-burgundy-deep/50">
        <Padlock className="h-4 w-4 text-gold" />
        Only your assigned gift-giver sees this list — never the organizer.
        <Bell className="h-4 w-4 text-softred" />
      </p>
    </div>
  );
}

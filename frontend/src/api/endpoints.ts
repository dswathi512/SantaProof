/**
 * Typed endpoints matching backend/handlers/api.py::_routes().
 * Phase 8A wrapped users; Phase 8B adds the exchange/participant/
 * restriction surface. Wishlists, assignments and recovery land in
 * later checkpoints.
 */

import type {
  DropoutOutcome,
  Exchange,
  ExchangeStatus,
  GiftProgress,
  GiftProgressSummary,
  GiftStatus,
  MyAssignment,
  Notification,
  OrganizerParticipationMode,
  Participant,
  ParticipantStatus,
  RecoveryProposalStatusResponse,
  Restriction,
  User,
  RecoveryResult,
  Wishlist,
  WishlistItem,
} from '../types';
import { apiRequest } from './client';

// -- users (Phase 8A) -------------------------------------------------------

/** GET /users/me — actor-scoped profile. 401 when the Cognito subject
 *  has no linked internal user yet (provisioning required). */
export function getMe(token: string): Promise<User> {
  return apiRequest<User>('/users/me', { token });
}

/** POST /users/provision — first-login provisioning. Identity-scoped:
 *  accepts verified claims without an existing link. */
export function provisionUser(
  token: string,
  input: { email: string; display_name: string },
): Promise<User> {
  return apiRequest<User>('/users/provision', {
    method: 'POST',
    token,
    body: input,
  });
}

// -- exchanges ---------------------------------------------------------------

export interface CreateExchangeInput {
  name: string;
  budget_amount: number;
  currency: string;
  /** ISO 8601 date (YYYY-MM-DD). */
  exchange_date: string;
  organizer_mode: OrganizerParticipationMode;
}

/** POST /exchanges — creates in DRAFT status. */
export function createExchange(
  token: string,
  input: CreateExchangeInput,
): Promise<Exchange> {
  return apiRequest<Exchange>('/exchanges', {
    method: 'POST',
    token,
    body: input,
  });
}

/** GET /exchanges — exchanges ORGANIZED by the caller only. */
export function listMyExchanges(token: string): Promise<Exchange[]> {
  return apiRequest<Exchange[]>('/exchanges', { token });
}

/** GET /exchanges/joined — exchanges where the caller holds a JOINED
 *  participant record. Identity comes from the JWT server-side; the
 *  response may overlap with listMyExchanges (organizer who also
 *  participates) — merge by exchange_id on the client. */
export function listJoinedExchanges(token: string): Promise<Exchange[]> {
  return apiRequest<Exchange[]>('/exchanges/joined', { token });
}

/** GET /exchanges/{id} — actor-scoped metadata (organizer or JOINED
 *  participant; everyone else gets a uniform 404). */
export function getExchange(token: string, exchangeId: string): Promise<Exchange> {
  return apiRequest<Exchange>(`/exchanges/${encodeURIComponent(exchangeId)}`, {
    token,
  });
}

export interface UpdateExchangeSettingsInput {
  name?: string;
  budget_amount?: number;
  currency?: string;
  exchange_date?: string;
}

/** PATCH /exchanges/{id}/settings — organizer-only, DRAFT/OPEN only. */
export function updateExchangeSettings(
  token: string,
  exchangeId: string,
  input: UpdateExchangeSettingsInput,
): Promise<Exchange> {
  return apiRequest<Exchange>(
    `/exchanges/${encodeURIComponent(exchangeId)}/settings`,
    { method: 'PATCH', token, body: input },
  );
}

/** POST /exchanges/{id}/transition — organizer-only lifecycle move. */
export function transitionExchange(
  token: string,
  exchangeId: string,
  target: ExchangeStatus,
): Promise<Exchange> {
  return apiRequest<Exchange>(
    `/exchanges/${encodeURIComponent(exchangeId)}/transition`,
    { method: 'POST', token, body: { target } },
  );
}

/** POST /exchanges/{id}/draw — organizer-only initial draw; requires
 *  OPEN and no existing generation. Returns the CLOSED exchange. */
export function runDraw(token: string, exchangeId: string): Promise<Exchange> {
  return apiRequest<Exchange>(
    `/exchanges/${encodeURIComponent(exchangeId)}/draw`,
    { method: 'POST', token },
  );
}

/** POST /exchanges/{id}/join — requires OPEN status; 409 on duplicate
 *  participation or non-OPEN exchange, 403 for ORGANIZER_ONLY self-join,
 *  404 for unknown IDs. No invitation codes exist in the backend. */
export function joinExchange(
  token: string,
  exchangeId: string,
): Promise<Participant> {
  return apiRequest<Participant>(
    `/exchanges/${encodeURIComponent(exchangeId)}/join`,
    { method: 'POST', token },
  );
}

// -- participants ------------------------------------------------------------

/** GET /exchanges/{id}/participants — roster for organizer or JOINED
 *  participant. Responses never include user_id. */
export function listParticipants(
  token: string,
  exchangeId: string,
): Promise<Participant[]> {
  return apiRequest<Participant[]>(
    `/exchanges/${encodeURIComponent(exchangeId)}/participants`,
    { token },
  );
}

/** GET /exchanges/{id}/participants/me — the caller's OWN participant
 *  record, resolved server-side from the JWT identity. 403/404 when the
 *  caller has not JOINED this exchange. */
export function getMyParticipant(
  token: string,
  exchangeId: string,
): Promise<Participant> {
  return apiRequest<Participant>(
    `/exchanges/${encodeURIComponent(exchangeId)}/participants/me`,
    { token },
  );
}

/** POST /exchanges/{id}/participants/{pid}/status — organizer may set
 *  REMOVED on others; self-service leave uses the /leave route. The
 *  frontend cannot currently self-identify its own participant_id
 *  (user_id is stripped from responses) — see Phase 8B notes. */
export function updateParticipantStatus(
  token: string,
  exchangeId: string,
  participantId: string,
  status: ParticipantStatus,
): Promise<Participant> {
  return apiRequest<Participant>(
    `/exchanges/${encodeURIComponent(exchangeId)}/participants/` +
      `${encodeURIComponent(participantId)}/status`,
    { method: 'POST', token, body: { status } },
  );
}

// -- restrictions ------------------------------------------------------------

/** GET /exchanges/{id}/restrictions — returns ONLY restrictions the
 *  caller created (backend privacy rule). Requires JOINED participant;
 *  organizer-only users get 403. */
export function listRestrictions(
  token: string,
  exchangeId: string,
): Promise<Restriction[]> {
  return apiRequest<Restriction[]>(
    `/exchanges/${encodeURIComponent(exchangeId)}/restrictions`,
    { token },
  );
}

/** DELETE /exchanges/{id}/restrictions/{recipientId} — removes the
 *  caller's OWN restriction on that recipient. The giver is resolved
 *  server-side; 404 when no such restriction exists, 409 outside
 *  DRAFT/OPEN. */
export function deleteRestriction(
  token: string,
  exchangeId: string,
  recipientParticipantId: string,
): Promise<void> {
  return apiRequest<void>(
    `/exchanges/${encodeURIComponent(exchangeId)}/restrictions/` +
      `${encodeURIComponent(recipientParticipantId)}`,
    { method: 'DELETE', token },
  );
}

/** GET /exchanges/{id}/restrictions/summary — aggregate boolean only.
 *  Available to the organizer and JOINED participants; never exposes
 *  counts, givers or pairings. */
export function getRestrictionsSummary(
  token: string,
  exchangeId: string,
): Promise<{ has_restrictions: boolean }> {
  return apiRequest<{ has_restrictions: boolean }>(
    `/exchanges/${encodeURIComponent(exchangeId)}/restrictions/summary`,
    { token },
  );
}

/** POST /exchanges/{id}/restrictions — the giver (actor's own
 *  participant record, supplied from GET participants/me) forbids
 *  buying for recipient_participant_id. The backend independently
 *  verifies giver ownership, membership and exchange state. */
export function addRestriction(
  token: string,
  exchangeId: string,
  input: { giver_participant_id: string; recipient_participant_id: string },
): Promise<Restriction> {
  return apiRequest<Restriction>(
    `/exchanges/${encodeURIComponent(exchangeId)}/restrictions`,
    { method: 'POST', token, body: input },
  );
}

// -- wishlists (Phase 8C) -----------------------------------------------------

/** Item payload for PUT /wishlist. The backend replaces the WHOLE list —
 *  there are no per-item endpoints, so add/edit/delete are
 *  read-modify-write operations on the items array. `item_id` is
 *  required by the model; the client generates it for new items. */
export type WishlistItemInput = WishlistItem;

/** GET /exchanges/{id}/wishlist — the caller's OWN wishlist only.
 *  Returns null when none exists. JOINED participants; readable while
 *  DRAFT/OPEN/CLOSED. */
export function getMyWishlist(
  token: string,
  exchangeId: string,
): Promise<Wishlist | null> {
  return apiRequest<Wishlist | null>(
    `/exchanges/${encodeURIComponent(exchangeId)}/wishlist`,
    { token },
  );
}

/** PUT /exchanges/{id}/wishlist — full-list replace. Editable only
 *  while the exchange is DRAFT or OPEN. */
export function putMyWishlist(
  token: string,
  exchangeId: string,
  items: WishlistItemInput[],
): Promise<Wishlist> {
  return apiRequest<Wishlist>(
    `/exchanges/${encodeURIComponent(exchangeId)}/wishlist`,
    { method: 'PUT', token, body: { items } },
  );
}

/** DELETE /exchanges/{id}/wishlist — removes the caller's whole
 *  wishlist. 204 on success; 404 when none exists. */
export function deleteMyWishlist(
  token: string,
  exchangeId: string,
): Promise<void> {
  return apiRequest<void>(
    `/exchanges/${encodeURIComponent(exchangeId)}/wishlist`,
    { method: 'DELETE', token },
  );
}

// -- assignments (Phase 8C) ---------------------------------------------------

/** GET /exchanges/{id}/my-assignment — the caller's own assignment in
 *  the active generation. Actor-scoped: no participant/giver/recipient
 *  parameters exist. Returns null before the draw or when the caller
 *  has no assignment; 409 assignments_unavailable when the stored
 *  generation is inconsistent with the roster. */
export function getMyAssignment(
  token: string,
  exchangeId: string,
): Promise<MyAssignment | null> {
  return apiRequest<MyAssignment | null>(
    `/exchanges/${encodeURIComponent(exchangeId)}/my-assignment`,
    { token },
  );
}

/** GET /exchanges/{id}/wishlist/assigned — the wishlist of the caller's
 *  OWN assigned recipient. The ONLY cross-participant read in the API;
 *  the recipient is resolved server-side from the caller's assignment —
 *  no recipient ID is accepted. Returns null when there is no
 *  assignment or the recipient has no wishlist. */
export function getAssignedWishlist(
  token: string,
  exchangeId: string,
): Promise<Wishlist | null> {
  return apiRequest<Wishlist | null>(
    `/exchanges/${encodeURIComponent(exchangeId)}/wishlist/assigned`,
    { token },
  );
}

// -- gift progress -------------------------------------------------------------

/** GET /exchanges/{id}/gift-progress — the caller's OWN gift progress.
 *  Returns null before the draw or when no record exists. Requires a
 *  consistent active assignment; ownership is resolved server-side. */
export function getMyGiftProgress(
  token: string,
  exchangeId: string,
): Promise<GiftProgress | null> {
  return apiRequest<GiftProgress | null>(
    `/exchanges/${encodeURIComponent(exchangeId)}/gift-progress`,
    { token },
  );
}

/** PUT /exchanges/{id}/gift-progress — upsert the caller's OWN progress.
 *  Only `status` is required; the remaining fields are optional extras
 *  validated by the backend model. 409 no_active_generation before the
 *  draw. */
export function putMyGiftProgress(
  token: string,
  exchangeId: string,
  input: {
    status: GiftStatus;
    transferability?: 'yes' | 'somewhat' | 'no';
    category?: string;
    compatible_categories?: string[];
    personalized?: boolean;
  },
): Promise<GiftProgress> {
  return apiRequest<GiftProgress>(
    `/exchanges/${encodeURIComponent(exchangeId)}/gift-progress`,
    { method: 'PUT', token, body: input },
  );
}

/** GET /exchanges/{id}/gift-progress/summary — organizer-only aggregate
 *  counts by status. Never includes participant IDs or per-person
 *  records. `has_active_draw` is false before the draw. */
export function getGiftProgressSummary(
  token: string,
  exchangeId: string,
): Promise<GiftProgressSummary> {
  return apiRequest<GiftProgressSummary>(
    `/exchanges/${encodeURIComponent(exchangeId)}/gift-progress/summary`,
    { token },
  );
}

// -- recovery (Phase 8D) ------------------------------------------------------

/** POST /exchanges/{id}/recovery/dropout — SELF-SERVICE: the actor's own
 *  JOINED participant record is resolved server-side; no participant ID
 *  is accepted. Requires CLOSED/COMPLETED exchange with an active
 *  generation. Returns an organizer-safe RecoveryResult summary. */
export function requestDropout(
  token: string,
  exchangeId: string,
): Promise<DropoutOutcome> {
  return apiRequest<DropoutOutcome>(
    `/exchanges/${encodeURIComponent(exchangeId)}/recovery/dropout`,
    { method: 'POST', token },
  );
}

/** POST /exchanges/{id}/redraw — organizer-only manual full redraw of
 *  the CURRENT JOINED roster as a new generation. Prior generations
 *  are retained; the active pointer moves forward. 409
 *  recovery_pending while a proposal awaits approval. */
export function redrawExchange(
  token: string,
  exchangeId: string,
): Promise<Exchange> {
  return apiRequest<Exchange>(
    `/exchanges/${encodeURIComponent(exchangeId)}/redraw`,
    { method: 'POST', token },
  );
}

/** GET /notifications — the caller's own in-app notifications,
 *  newest first. Actor-scoped; there is no organizer read path. */
export function listNotifications(token: string): Promise<Notification[]> {
  return apiRequest<Notification[]>('/notifications', { token });
}

/** POST /notifications/{id}/read — mark the caller's own notification
 *  read. 204 on success; 404 when the ID isn't theirs. */
export function markNotificationRead(
  token: string,
  notificationId: string,
): Promise<void> {
  return apiRequest<void>(
    `/notifications/${encodeURIComponent(notificationId)}/read`,
    { method: 'POST', token },
  );
}

/** POST /exchanges/{id}/recovery/approve — organizer-only approval of
 *  the pending proposal. 409 no_pending_recovery / stale_proposal /
 *  recovery_pending as applicable. */
export function approveRecovery(
  token: string,
  exchangeId: string,
): Promise<RecoveryResult> {
  return apiRequest<RecoveryResult>(
    `/exchanges/${encodeURIComponent(exchangeId)}/recovery/approve`,
    { method: 'POST', token },
  );
}

/** POST /exchanges/{id}/recovery/reject — organizer-only rejection of
 *  the pending proposal. 204 on success. */
export function rejectRecovery(
  token: string,
  exchangeId: string,
): Promise<void> {
  return apiRequest<void>(
    `/exchanges/${encodeURIComponent(exchangeId)}/recovery/reject`,
    { method: 'POST', token },
  );
}

/** POST /exchanges/{id}/recovery/retry — organizer-only recompute for
 *  an already-dropped participant. `participantId` comes from the
 *  organizer-visible roster (dropped_out participants only). */
export function retryRecovery(
  token: string,
  exchangeId: string,
  participantId: string,
): Promise<RecoveryResult> {
  return apiRequest<RecoveryResult>(
    `/exchanges/${encodeURIComponent(exchangeId)}/recovery/retry`,
    { method: 'POST', token, body: { participant_id: participantId } },
  );
}

/** GET /exchanges/{id}/recovery/proposal — organizer-only view of the
 *  pending recovery proposal plus metadata-only history. Participants
 *  get 403. `pending` is null when nothing awaits approval. */
export function getRecoveryProposal(
  token: string,
  exchangeId: string,
): Promise<RecoveryProposalStatusResponse> {
  return apiRequest<RecoveryProposalStatusResponse>(
    `/exchanges/${encodeURIComponent(exchangeId)}/recovery/proposal`,
    { token },
  );
}

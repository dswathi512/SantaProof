// SantaProof shared data contracts.
// Field names and enum values mirror backend/models/ (snake_case, ISO 8601
// date/time strings). Keep in sync — enforced by backend contract tests.

export type ExchangeStatus =
  | 'draft'
  | 'open'
  | 'closed'
  | 'completed'
  | 'cancelled';

export type OrganizerParticipationMode =
  | 'organizer_only'
  | 'organizer_and_participant';

export type ParticipantStatus = 'joined' | 'dropped_out' | 'removed';

export type GiftStatus = 'not_started' | 'planning' | 'purchased' | 'wrapped_ready';

export type GiftTransferability = 'yes' | 'somewhat' | 'no';

export type RecoveryStatus =
  | 'success'
  | 'no_valid_plan'
  | 'requires_approval'
  | 'failed';

export type PrivacyRisk = 'low' | 'medium' | 'high';

export type PurchaseDisruption = 'none' | 'low' | 'medium' | 'high';

export interface User {
  user_id: string;
  email: string;
  display_name: string;
  created_at: string;
  email_verified: boolean;
}

export interface Exchange {
  exchange_id: string;
  name: string;
  budget_amount: number;
  currency: string;
  exchange_date: string;
  status: ExchangeStatus;
  created_at: string;
  organizer_mode: OrganizerParticipationMode;
  active_generation: number | null;
}

export interface Participant {
  participant_id: string;
  exchange_id: string;
  participation_status: ParticipantStatus;
  joined_at: string;
  /** Roster-only recognition label resolved from the user's profile.
   *  Present on GET /participants responses; never an identifier. */
  display_name?: string | null;
}

export interface Restriction {
  exchange_id: string;
  giver_id: string;
  recipient_id: string;
}

export interface WishlistItem {
  item_id: string;
  title: string;
  description: string | null;
  category: string | null;
  url: string | null;
  estimated_price: number | null;
}

export interface Wishlist {
  wishlist_id: string;
  participant_id: string;
  items: WishlistItem[];
  updated_at: string;
}

export interface Assignment {
  exchange_id: string;
  giver_id: string;
  recipient_id: string;
  generation: number;
  created_at: string;
}

export interface GiftProgress {
  exchange_id: string;
  giver_id: string;
  status: GiftStatus;
  transferability: GiftTransferability | null;
  category: string | null;
  compatible_categories: string[] | null;
  personalized: boolean | null;
}

/** Organizer-safe aggregate of gift progress — counts by status only,
 *  never participant IDs or per-person records. */
export interface GiftProgressSummary {
  has_active_draw: boolean;
  total: number;
  by_status: Record<GiftStatus, number>;
}

export type RecoveryProposalStatus =
  | 'pending'
  | 'activated'
  | 'rejected'
  | 'stale';

/** Organizer-safe view of a pending recovery proposal — metadata and
 *  the RecoveryResult summary only; never assignment mappings. */
export interface PendingRecoveryProposal {
  proposal_id: string;
  attempt: number;
  status: RecoveryProposalStatus;
  dropped_participant_id: string;
  base_generation: number;
  plan_generation: number;
  changed_count: number;
  privacy_risk: PrivacyRisk;
  purchase_disruption: PurchaseDisruption;
  requires_organizer_approval: boolean;
  result: RecoveryResult;
  created_at: string;
}

/** Metadata-only history entry — no proposal payload or assignments. */
export interface RecoveryProposalHistoryEntry {
  exchange_id: string;
  proposal_id: string;
  attempt: number;
  status: RecoveryProposalStatus;
  dropped_participant_id: string;
  base_version: number;
  base_generation: number;
  result: RecoveryResult;
  created_at: string;
  resolved_at: string | null;
  roster_version: number | null;
}

export interface RecoveryProposalStatusResponse {
  pending: PendingRecoveryProposal | null;
  history: RecoveryProposalHistoryEntry[];
}

/** Participant-safe view of the caller's OWN assignment — the only
 *  assignment shape the API exposes. No giver id, no full mapping. */
export interface MyAssignment {
  exchange_id: string;
  generation: number;
  recipient_participant_id: string;
}

export interface RecoveryResult {
  status: RecoveryStatus;
  generation: number;
  privacy_risk: PrivacyRisk;
  purchase_disruption: PurchaseDisruption;
  changed_count: number;
  gift_issues: string[];
  privacy_exceptions: string[];
  requires_organizer_approval: boolean;
}

/** Participant-safe dropout outcome — status and generation ONLY.
 *  The backend never sends recovery diagnostics (changed counts, gift
 *  issues, privacy risk, purchase disruption) to the dropped
 *  participant; those stay organizer-only on RecoveryResult. */
export interface DropoutOutcome {
  status: RecoveryStatus;
  generation: number;
}

export type NotificationKind =
  | 'assignment_updated'
  | 'draw_complete'
  | 'recovery_proposed'
  | 'organizer_review';

/** In-app notification — generic participant-safe content only.
 *  Never contains assignment mappings, recipients or diagnostics. */
export interface Notification {
  notification_id: string;
  user_id: string;
  exchange_id: string;
  kind: NotificationKind;
  generation: number;
  created_at: string;
  read_at: string | null;
}

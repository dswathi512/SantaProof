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

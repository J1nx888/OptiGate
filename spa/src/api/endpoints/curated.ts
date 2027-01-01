/** Shapes every curated integration's admin API shares: its requests'
 *  "declined before" note (internal #170), its people's devices, and its usage
 *  history. Each integration's own endpoint file builds on these. */

/** One person's earlier declines of the same thing. */
export interface PreviousDecline {
  name: string;
  /** The person asking now is the one it was declined for. */
  same_requester: boolean;
  count: number;
  last_declined_at: string;
  /** The parent's latest note, if one was written. */
  note: string | null;
  /** The latest decline came from blocking it, not from answering a request. */
  automatic: boolean;
}

/** Declined in the last month: the thing asked for (`item`) and what it
 *  belongs to (`channel`, such as a video's channel). */
export interface PreviousDeclines {
  item: PreviousDecline[];
  channel: PreviousDecline[];
}

/** One of a person's devices. Not bump-eligible means the Watch page
 *  can't play there, and the service is blocked on it for a switched-on
 *  person. */
export interface CuratedDevice {
  id: number;
  label: string;
  bump_eligible: boolean;
}

/** The API's most recent failed call, for the usage card. */
export interface ApiCallProblem {
  ts: string;
  method: string;
  purpose: string;
  outcome: string;
  detail: string | null;
}

/** How the service took the last request sent with the key or details in use now
 *  (common/credential_check.py); null when none was sent yet. */
export type CredentialCheck = { worked: boolean; at: string } | null;

/** A category that carries an integration's own domains (an integration's page, "Categories that
 *  block it"), and whether it still blocks the Watch page for switched-on people. */
export interface BlockingCategory {
  id: number;
  name: string;
  blocks: boolean;
}

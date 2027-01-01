import { useQuery } from '@tanstack/react-query';

import { API_BASE, api, LONG_TIMEOUT_MS } from '../client';
import type { NoticeResponse } from '../types';
import { adminPhoneKeys } from './adminPhones';
import { deviceKeys } from './devices';
import type { SafetyCheckerState } from './health';
import { metaKeys } from './meta';
import { userKeys } from './users';

/** controller/tunnel_status.py's statuses (internal #214). */
export type PeerStatus = 'pending' | 'connected' | 'not_seen' | 'vpn_off';

/** What a phone's app last reported: the VPN stays on and blocks everything
 *  outside it, or doesn't, or a parent's emergency bypass is on. Null before
 *  its first report, and always for a device with only the VPN app. */
export type Protection = 'on' | 'off' | 'bypassed';

/** One device protected away from home. */
export interface ProtectedDevice {
  device_id: number;
  label: string | null;
  mac_address: string;
  /** Its address inside the tunnel range. */
  address: string;
  status: PeerStatus;
  status_changed_at: string | null;
  last_handshake_at: string | null;
  /** Its tunnel connects from the home network: it reaches the box directly. */
  at_home: boolean;
  /** When the "not seen" alert went out, while the device has not come back. */
  alerted_at: string | null;
  protection: Protection | null;
  /** A parent acknowledged it is Not seen, which keeps it out of the
   *  banner; null once it connects again. */
  acknowledged_at: string | null;
}

export interface AwaySetup {
  enabled: boolean;
  /** host:port the phones connect to; '' until set. */
  endpoint: string;
  range: string;
  not_seen_minutes: number;
  asleep_minutes: number;
  default_port: number;
  /** The box has a key for the tunnel but can't open it; absent from a box before internal #819. */
  key_unreadable?: boolean;
}

export interface AwaySetupInput {
  enabled: boolean;
  endpoint: string;
  range: string;
  not_seen_minutes: number;
  asleep_minutes: number;
}

/** The topic and token are never sent back, only whether each is set. */
export interface ParentAlertsView {
  server: string;
  topic_set: boolean;
  token_set: boolean;
}

/** `topic` and `token`: left out keeps the stored value, '' clears it. */
export interface ParentAlertsInput {
  server: string;
  topic?: string;
  token?: string;
}

/** common/ddns.py: the token is never sent back. The rest is what the last
 *  check found for `name`, '' when nothing has been checked for it. */
export interface DynamicDnsView {
  token_set: boolean;
  /** The endpoint's host when it is a name; '' otherwise. */
  name: string;
  address: string;
  updated_at: string;
  checked_at: string;
  error: string;
  /** Whether the box keeps the public address right; null without one. */
  upkeep: 'kept' | 'not_kept' | 'waiting' | 'failed' | null;
}

/** The OptiGate app release managed phones install (internal #214 Phase 2 slice 2). */
export interface ManagedAppRelease {
  version_code: number;
  version_name: string;
  /** The APK's SHA-256. */
  sha256: string;
  size: number;
  /** The signing certificate's SHA-256, kept from the first upload. */
  signer_sha256: string;
  uploaded_at: string;
}

export interface AwayView {
  setup: AwaySetup;
  alerts: ParentAlertsView;
  ddns: DynamicDnsView;
  devices: ProtectedDevice[];
  /** null until a parent uploads the app. */
  app: ManagedAppRelease | null;
  /** The managed phones, by name; absent from a box before it. */
  app_phones?: AppPhone[];
}

/** One managed phone, as the app card shows it (internal #599). */
export interface AppPhone {
  device_id: number;
  label: string;
  app_version: string;
  /** The largest update it can take now; null from an app before it said. */
  max_bytes: number | null;
  refused: RefusedAppUpdate | null;
}

/** The update a phone couldn't take, and why (common reasons in RefusedUpdate.tsx). */
export interface RefusedAppUpdate {
  version: string;
  reason: string;
}

/** What the OptiGate app last reported (internal #214 Phase 2). */
export interface ManagedHeartbeat {
  always_on: boolean;
  lockdown: boolean;
  policy_version: number;
  app_version: string;
  battery_percent: number;
  /** Battery is Unrestricted for the app, as the phone's Settings shows it. */
  battery_unrestricted: boolean;
  phone_time_ms: number;
  uptime_seconds: number;
  /** Off battery optimization, so deep sleep doesn't hold back its reports
   *  (internal #446); absent or null from an app before it said. */
  doze_exempt?: boolean | null;
  /** How location sharing stands on the phone (internal #532); absent or null
   *  while sharing is off or from an app before it. */
  location_state?: LocationState | null;
  /** Whether USB debugging is open on the phone (internal #549); absent or null
   *  from an app before it. */
  debugging?: boolean | null;
  /** How safety scanning stands on the phone (internal #534); absent or null
   *  from an app before it. */
  safety_state?: SafetyState | null;
  /** Why scanning is degraded; absent or null from an app before it. */
  safety_reasons?: SafetyReason[] | null;
  /** Photos and videos found since scanning was turned on and not yet
   *  checked; absent or null before the phone's first unlock. */
  safety_waiting?: number | null;
  /** When the phone found the oldest of them, epoch ms. */
  safety_oldest_found_ms?: number | null;
  /** How many were deleted before they could be checked. */
  safety_vanished?: number | null;
  /** How many photos were checked since scanning was turned on (slice 2d):
   *  a count only; absent or null from an app before it. */
  safety_checked?: number | null;
  /** Each model's state (design note 4.9); absent or null from an app
   *  before it, or while scanning is off. */
  safety_models?: SafetyModel[] | null;
  /** What each reader of texts and searches read since scanning was turned
   *  on (internal #535, design note 11.3): counts and times only; absent or null
   *  from an app before it, or while scanning is off. */
  safety_reads?: SafetyRead[] | null;
  /** The 60-day setup scan (slice 3e): how many photos it set out to check
   *  and how many are left, both or neither; absent or null from an app before it. */
  safety_setup_total?: number | null;
  safety_setup_left?: number | null;
  /** Why it waits; null while it runs or is done. */
  safety_setup_waiting?: SetupWaiting | null;
  /** Safety alerts the phone holds that this box hasn't taken, and when it
   *  made the oldest, epoch ms (internal #819); absent or null from an app before it. */
  safety_unsent?: number | null;
  safety_unsent_since_ms?: number | null;
  /** The app update the phone couldn't take and why (internal #599), both or
   *  neither; absent or null otherwise. */
  update_refused_version?: string | null;
  update_refused_reason?: string | null;
}

/** One safety scanning model on the phone (internal #534, design note 4.9). */
export interface SafetyModel {
  model: string;
  state: SafetyModelState;
  /** Why it failed; null unless it did. */
  reason: SafetyModelReason | null;
  /** Bytes downloaded so far and the file's size, while downloading. */
  received: number | null;
  size: number | null;
}

/** One reader of texts or searches on the phone (internal #535, design note 11.3). */
export interface SafetyRead {
  reader: SafetyReader;
  count: number;
  /** When it last read one, the phone's epoch ms; null while the count is 0. */
  last_ms: number | null;
}

export type SafetyReader =
  'sms' | 'mms' | 'screen' | 'notification' | 'chrome' | 'google_app' | 'conversation';

export type SafetyModelState = 'checking' | 'downloading' | 'ready' | 'failed';

export type SafetyModelReason = 'mismatch' | 'self_check' | 'unloadable';

/** What the phone says about safety scanning (internal #534, design note 4.1). */
export type SafetyState = 'scanning' | 'degraded' | 'waiting' | 'no_permission' | 'off';

/** Why safety scanning is degraded on the phone. */
export type SafetyReason =
  'no_all_files' | 'model_failed' | 'no_texts' | 'no_screen' | 'no_notifications';

/** What the phone says about its location while sharing is on (internal #532). */
export type LocationState = 'sharing' | 'waiting' | 'location_off' | 'no_permission';

/** Location sharing on a managed phone (internal #532): no position, only the switch. */
export interface ManagedLocation {
  sharing: boolean;
  /** The child may turn Location off; otherwise it is locked on. */
  unlocked: boolean;
  /** A Locate now is waiting for the phone's answer; absent from a box before it. */
  locating?: boolean;
}

/** The phone's last position, for an admin who asked; Events records each look. */
export interface LocationPosition {
  latitude: number;
  longitude: number;
  accuracy_m: number;
  fixed_at: string;
  received_at: string;
  provider: string;
}

export interface LocationView {
  /** null until the phone has sent one. */
  position: LocationPosition | null;
}

/** A parent paused the phone (only the apps bedtime leaves) or locked it
 *  (calls only), internal #449 and #448. */
export type HoldLevel = 'pause' | 'lock';

export interface ManagedHold {
  level: HoldLevel;
  since: string;
}

/** A managed phone's current parent code and its authenticator QR code (internal #484). */
export interface ParentCodeResponse extends NoticeResponse {
  code: string;
  seconds_left: number;
  /** An otpauth:// link as a QR image: the secret itself. */
  authenticator_qr: string;
}

/** A phone the OptiGate app manages as device owner. */

/** Which code opened Parent options on the phone. */
export type BypassCode = 'parent_code' | 'recovery_code';

/** How an emergency bypass ended. */
export type BypassEnding =
  'box_back' | 'time_up' | 'phone' | 'dashboard' | 'removed' | 'superseded';

/** A phone's emergency bypasses: the one that is on, and the last few that ended. */
export interface ManagedBypass {
  active: {
    since: string;
    /** Null: until OptiGate is back. */
    until: string | null;
    code: BypassCode;
    /** A parent asked here to end it; the phone does at its next check-in. */
    restore_requested: boolean;
  } | null;
  recent: {
    since: string;
    until: string | null;
    ended: string;
    code: BypassCode;
    ending: BypassEnding;
  }[];
}

/** Single-app mode (internal #716): the phone's owner pinned it to one app. */
export interface ManagedSingleApp {
  active: {
    package: string;
    /** The app's name as the phone reported it, or its package. */
    app: string;
    since: string;
    /** A parent asked here to end it; the phone does at its next check-in. */
    end_requested: boolean;
  } | null;
}

/** How the last Check in now went: `waiting` for the phone, `answered` with a
 *  report, or after a minute and a half `not_reporting` (it heard the box, but
 *  no report came) or `unreachable`. */
export type CheckInState = 'waiting' | 'answered' | 'not_reporting' | 'unreachable';

export interface ManagedPhone {
  app_version: string;
  heartbeat: ManagedHeartbeat | null;
  heartbeat_at: string | null;
  /** Null when none was asked for in the last minutes; absent from a box before it. */
  check_in?: CheckInState | null;
  protection: Protection | null;
  /** When the phone said it showed the parent its recovery code. */
  recovery_set_at: string | null;
  /** The phone has a parent code the dashboard can show (internal #484). */
  parent_code: boolean;
  enrolled_at: string;
  /** A parent asked to remove management; the phone hasn't done it yet. */
  removal_requested_at: string | null;
  /** A "protection was changed" alert went out and protection isn't back yet. */
  protection_alert_open: boolean;
  /** A parent's pause or lock, until they end it; null while neither. */
  hold: ManagedHold | null;
  /** Bedtime and downtime are off until then, turned off on the phone
   *  itself with the parent code; null while they aren't. */
  screen_time_off_until: string | null;
  /** Location sharing (internal #532); absent from a box before it. */
  location?: ManagedLocation | null;
  /** USB debugging (internal #549): the end of an open window, or null; absent from a box before it. */
  debugging?: { until: string | null } | null;
  /** Emergency bypasses a parent turned on on the phone; absent from a box before them. */
  bypass?: ManagedBypass | null;
  /** Single-app mode (internal #716); absent from a box before it. */
  single_app?: ManagedSingleApp | null;
  /** Safety scanning (internal #534): whether a parent has it on; absent from a box before it. */
  safety?: {
    scanning: boolean;
    /** Which categories push (step 3); absent from a box before it. */
    categories?: SafetyCategory[];
    /** Whether its search alerts push (internal #535); absent from a box before it. */
    push_searches?: boolean;
    /** The box's own checker; absent from a box where it wasn't optional. */
    checker?: SafetyCheckerState;
  } | null;
  /** Install approvals (slice 3). */
  apps: ManagedApps | null;
  /** The person's bedtime apps (slice 4); null for a phone without a person. */
  bedtime: PhoneAppLists | null;
  /** The person's limits and today's use (slice 5); null without a person. */
  limits: ManagedLimits | null;
}

/** Minutes a day in one app, and today's use on all the person's phones. */
export interface AppLimit {
  package: string;
  label: string;
  minutes: number;
  used: number;
  extra: number;
}

/** A child's "Ask for more time" waiting for a parent; package null is the whole phone. */
export interface TimeRequest {
  id: number;
  package: string | null;
  label: string | null;
  created_at: string;
}

/** Daily and per-app limits on a person's managed phones (slice 5). */
export interface ManagedLimits {
  /** Minutes a day, Monday first; null is no limit. */
  days: (number | null)[];
  apps: AppLimit[];
  /** This phone's apps, with today's minutes on all the person's phones. */
  known: (PhoneAppChoice & { used: number })[];
  today: { date: string; minutes: number | null; used: number; extra: number };
  requests: TimeRequest[];
  /** Today's answered requests and time added unasked, oldest first (internal #456). */
  answers: TimeAnswer[];
  /** Whether this phone may count the time apps are open; null before its first report. */
  usage_access: boolean | null;
}

/** A request a parent answered today (`asked`), or time they added unasked.
 *  `minutes` null is a no; package null is the whole phone. */
export interface TimeAnswer {
  package: string | null;
  label: string | null;
  minutes: number | null;
  at: string;
  asked: boolean;
  /** The time this answer added, to take back; null for a no (internal #483). */
  extra_id: number | null;
  /** A parent took the time back. */
  taken_back: boolean;
  /** A parent added it on the phone itself, behind the parent code. */
  on_phone: boolean;
}

/** The minutes in a day: the most a limit or extra time can be. */
export const MAX_MINUTES = 24 * 60;

/** Extra time of a whole day means no limit for the rest of today (internal #454). */
export const UNLIMITED = MAX_MINUTES;

/** The quick choices of extra time; a parent can also type any amount. */
export const GRANTS = [15, 30, 60] as const;

/** An app a managed phone reported, as a parent picks it for screen time.
 *  `devices`, the phones that have it, comes only in a schedule's list. */
export interface PhoneAppChoice {
  package: string;
  label: string;
  devices?: string[];
}

/** A screen-time app list and the apps it can be picked from (slice 4). */
export interface PhoneAppLists {
  apps: PhoneAppChoice[];
  known: PhoneAppChoice[];
}

export type AppDecision = 'approved' | 'not_approved';

/** One app the managed phone reported, against its person's list. */
export interface ManagedAppItem {
  package: string;
  label: string;
  /** Came with the phone: turning it down hides it instead of uninstalling it. */
  preloaded: boolean;
  /** False for an app Android won't let the app pause; it is always allowed. */
  pausable: boolean;
  /** null: waiting for a parent. */
  decision: AppDecision | null;
  /** From the phone's first report, reviewed here instead of an alert each. */
  review: boolean;
  /** null for an app not on this phone. */
  first_seen_at: string | null;
  /** False for a decided app this phone doesn't have, e.g. one uninstalled after a parent turned it down. */
  on_phone: boolean;
}

/** Install approvals for a managed phone: they belong to its person. */
export interface ManagedApps {
  person: { id: number; name: string } | null;
  on: boolean;
  apps: ManagedAppItem[];
}

/** The device page's part (DeviceDetail.away). */
export interface DeviceAway {
  /** The household switch. */
  enabled: boolean;
  peer: ProtectedDevice | null;
  managed: ManagedPhone | null;
  /** An app is uploaded, so the phone setup kit can be downloaded. */
  app_ready: boolean;
}

/** The OptiGate app's one-time enrolment code. */
export interface EnrolmentCode extends NoticeResponse {
  /** An SVG data URI. */
  qr: string;
  expires_at: string;
}

/** A configuration made for one phone, shown once and never stored. */
export interface IssuedConfig extends NoticeResponse {
  address: string;
  config: string;
  /** The configuration as a QR code, an SVG data URI. */
  qr: string;
}

export const awayKeys = {
  view: ['away-from-home'] as const,
  /** Under /meta's key, so whatever refreshes the banner and Home refreshes the alerts. */
  safetyAlerts: [...metaKeys.all, 'safety-alerts'] as const,
  safetyTranscript: (deviceId: number, alertId: number) =>
    ['away-from-home', 'safety-transcript', deviceId, alertId] as const,
};

/** How a parent hears of a category: a push, only in the list, or not at all. */
export type SafetyHandling = 'push' | 'list' | 'off';

/** A category of safety alerts and a parent's choice for it (internal #534 step 3). */
export interface SafetyCategory {
  category: string;
  handling: SafetyHandling;
}

/** What an alert's finding was in. */
export type SafetyMedium = 'text' | 'search' | 'picture' | 'video';

/** A safety alert from a managed phone (internal #534), as listed: never what was found. */
export interface SafetyFinding {
  id: number;
  device_id: number;
  /** The phone's label. */
  device: string;
  /** The child whose phone it is; both null when it is nobody's. */
  user_id: number | null;
  person: string | null;
  kind: SafetyFindingKind;
  /** What it may show, e.g. nudity or weapons; null for a deletion. */
  category: string | null;
  /** Always "possible" for a finding, never "found"; null for a deletion. */
  confidence: string | null;
  found_at: string;
  received_at: string;
  state: SafetyFindingState;
  false_alarm: boolean;
  /** Or marked, which stops its banner the same way. */
  opened: boolean;
  /** Self-harm is among what it was flagged for. */
  self_harm: boolean;
  /** Null for anything but a finding. */
  found_in: SafetyMedium | null;
  /** Who a text message was with: a contact's name, or a number; null for anything else. */
  party: string | null;
  /** The box has its photo or video, or is receiving it. */
  has_photo: boolean;
}

/** What a parent says of alerts: how they dealt with them, or a false alarm. */
export interface SafetyMark {
  state: SafetyFindingState;
  false_alarm: boolean;
}

/** One text of a conversation, as an alert carries it (internal #535). */
export interface MessageLine {
  direction: 'in' | 'out';
  text: string;
  sent_ms: number;
}

/** Where a search was made (internal #535). */
export type SearchBrowser = 'chrome' | 'google_app';

/** One search, as an alert carries it among those around a flagged one (internal #535). */
export interface SearchLine {
  browser: SearchBrowser;
  text: string;
  sent_ms: number;
}

export type SafetyFindingKind =
  'sexual_path' | 'other_flag' | 'deleted_unscanned' | 'queue_expired' | 'degraded';

export type SafetyFindingState = 'new' | 'reviewed' | 'dismissed' | 'talked';

/** Why the 60-day setup scan waits: it runs only while the phone charges, and while there's room to send. */
export type SetupWaiting = 'charging' | 'room';

/** The phone's text record: where and what kind of file, never its content. */
export interface SafetyFindingRecord {
  source?: string;
  /** The file's name, so a parent can find it on the phone. */
  name?: string;
  folder?: string;
  mime_type?: string;
  size_bytes?: number;
  width?: number;
  height?: number;
  level?: string;
  /** The words the phone read in the picture, a line each (step 3). */
  words?: string;
  /** Those of its lines that were flagged. */
  flagged_lines?: string[];
  /** Everything it was flagged for, its own category among them. */
  categories?: string[];
  /** Flagged for what it shows, or only for its words; a text, or its conversation as the box judged it (internal #535). */
  flagged_by?: 'picture' | 'words' | 'conversation';
  /** Found by the 60-day setup scan (slice 3e), among what was already on the phone. */
  setup?: true;
  /** The file's own date, taken or added, epoch ms. */
  dated_ms?: number;
  /** A video (step 4): its length, how many frames were checked, and where it was flagged, in ms. */
  video?: true;
  duration_ms?: number;
  frames_checked?: number;
  flagged_at_ms?: number[];
  /** Too large to send (step 4c): only the frame that flagged it was sent, as a photo. */
  frame_only?: true;
  /** Changed on the phone after its check (step 4c): nothing was sent. */
  file_changed?: true;
  /** On the sexual path on one nudity model's word only: listed, not pushed. */
  one_model?: true;
  /** A text message (internal #535): who with, sent or received, when, its text, and the texts around it. */
  message?: true;
  direction?: 'in' | 'out';
  party?: string;
  text?: string;
  sent_ms?: number;
  /** A message's texts, or a search's searches. */
  before?: MessageLine[] | SearchLine[];
  /** Added once those after it came. */
  after?: MessageLine[] | SearchLine[];
  /** A search (internal #535): its words are `text`, made in a browser on a search engine. */
  search?: true;
  browser?: SearchBrowser;
  engine?: string;
}

/** The photo of an alert flagged for weapons or drugs (slice 2f) or for its words (3d), or its video (step 4);
 *  no other alert has one. */
export interface SafetyPhoto {
  state: 'stored' | 'receiving' | 'deleted';
  video: boolean;
  /** How to turn it, 1 to 8 as EXIF counts. */
  rotation: number;
  /** It goes with its alert, at the latest then. */
  kept_until: string;
  /** A stored video's transcript (step 4d); null for anything else. */
  transcript: SafetyTranscriptState | null;
}

/** Where a video's transcript is: not yet begun, being made, there, no sound, it couldn't be made, or this
 *  box has no checker to make it. */
export type SafetyTranscriptState =
  'waiting' | 'working' | 'done' | 'none' | 'failed' | 'no_checker';

/** One line of a video's transcript, with what it was flagged for. */
export interface TranscriptLine {
  start_ms: number;
  end_ms: number;
  text: string;
  categories: string[];
}

export interface SafetyTranscript {
  state: SafetyTranscriptState;
  segments: TranscriptLine[];
}

/** One alert in full, as opening it answers. */
export interface SafetyFindingDetail extends Pick<
  SafetyFinding,
  | 'id'
  | 'kind'
  | 'category'
  | 'confidence'
  | 'found_at'
  | 'received_at'
  | 'state'
  | 'false_alarm'
  | 'opened'
> {
  record: SafetyFindingRecord;
  /** null when the phone sent none. */
  photo: SafetyPhoto | null;
  /** What its video's sound was flagged for (step 4d), never its words. */
  heard?: string[];
}

const ALERTS_REFRESH_MS = 30_000;

/** Every phone's safety alerts, or one phone's. */
export function useSafetyFindingsQuery(deviceId?: number) {
  return useQuery({
    queryKey: awayKeys.safetyAlerts,
    queryFn: async () => (await api.get<{ alerts: SafetyFinding[] }>('/safety-alerts')).data.alerts,
    refetchInterval: ALERTS_REFRESH_MS,
    select: (alerts) =>
      deviceId === undefined ? alerts : alerts.filter((alert) => alert.device_id === deviceId),
  });
}

/** A change shows on the Integrations page, the device pages and the Admin
 *  phones card, whose readiness and bookmark follow the tunnel's settings
 *  (internal #463). */
export const AWAY_INVALIDATE = [awayKeys.view, deviceKeys.all, userKeys.all, adminPhoneKeys.view];

/** The phone setup kit's download, under /api/v1 (docs/features/phone-setup.md). */
export const SETUP_KIT_PATH = '/away-from-home/app/setup-kit';

/** The phone setup guide, and its part for a phone OptiGate already manages. */
/** The integration's page. */
export const AWAY_PATH = '/integrations/away-from-home';
export const SETUP_GUIDE = `${AWAY_PATH}/phone-setup`;
export const SETUP_GUIDE_FIX = `${SETUP_GUIDE}#fix`;

export function useAwayQuery() {
  return useQuery({
    queryKey: awayKeys.view,
    queryFn: async () => (await api.get<AwayView>('/away-from-home')).data,
  });
}

const devicePath = (deviceId: number) => `/devices/${String(deviceId)}/away`;
const managedPath = (deviceId: number) => `/devices/${String(deviceId)}/managed`;

export const awayApi = {
  saveSetup: async (body: AwaySetupInput) =>
    (await api.put<NoticeResponse>('/away-from-home/setup', body)).data,
  makeBoxKey: async () => (await api.post<NoticeResponse>('/away-from-home/box-key')).data,
  saveAlerts: async (body: ParentAlertsInput) =>
    (await api.put<NoticeResponse>('/away-from-home/alerts', body)).data,
  testAlert: async () => (await api.post<NoticeResponse>('/away-from-home/alerts/test')).data,
  /** '' removes the token. */
  saveDdns: async (token: string) =>
    (await api.put<NoticeResponse>('/away-from-home/ddns', { token })).data,
  turnOn: async (deviceId: number) => (await api.post<IssuedConfig>(devicePath(deviceId))).data,
  newQr: async (deviceId: number) =>
    (await api.post<IssuedConfig>(`${devicePath(deviceId)}/new-qr`)).data,
  turnOff: async (deviceId: number) =>
    (await api.delete<NoticeResponse>(devicePath(deviceId))).data,
  acknowledge: async (deviceId: number) =>
    (await api.post<NoticeResponse>(`${devicePath(deviceId)}/acknowledge`)).data,
  /** `replace`: a parent agreed that the phone managed now is cut off. */
  enrolmentCode: async ({ deviceId, replace }: { deviceId: number; replace: boolean }) =>
    (await api.post<EnrolmentCode>(`${managedPath(deviceId)}/enrolment`, { replace })).data,
  parentCode: async ({ deviceId, admin_password }: { deviceId: number; admin_password: string }) =>
    (await api.post<ParentCodeResponse>(`${managedPath(deviceId)}/parent-code`, { admin_password }))
      .data,
  removeManagement: async (deviceId: number) =>
    (await api.delete<NoticeResponse>(managedPath(deviceId))).data,
  forgetPhone: async (deviceId: number) =>
    (await api.post<NoticeResponse>(`${managedPath(deviceId)}/forget`)).data,
  setHold: async ({ deviceId, hold }: { deviceId: number; hold: HoldLevel | null }) =>
    (await api.put<NoticeResponse>(`${managedPath(deviceId)}/hold`, { hold })).data,
  setLocation: async ({
    deviceId,
    sharing,
    unlocked,
  }: {
    deviceId: number;
    sharing: boolean;
    unlocked: boolean;
  }) =>
    (await api.put<NoticeResponse>(`${managedPath(deviceId)}/location`, { sharing, unlocked }))
      .data,
  /** Safety scanning on the phone on or off (internal #534). */
  setSafety: async ({ deviceId, scanning }: { deviceId: number; scanning: boolean }) =>
    (await api.put<NoticeResponse>(`${managedPath(deviceId)}/safety`, { scanning })).data,
  /** Which safety alerts push, are only listed, or aren't raised (internal #534 step 3). */
  setSafetyCategory: async ({
    deviceId,
    category,
    handling,
  }: { deviceId: number } & SafetyCategory) =>
    (
      await api.put<NoticeResponse>(`${managedPath(deviceId)}/safety/categories`, {
        category,
        handling,
      })
    ).data,
  /** Whether a phone's search alerts push, or are only listed (internal #535). */
  setSafetySearchPush: async ({ deviceId, push }: { deviceId: number; push: boolean }) =>
    (await api.put<NoticeResponse>(`${managedPath(deviceId)}/safety/searches`, { push })).data,
  /** Hides the banner that safety scanning can't fully work for a day. */
  acknowledgeSafety: async (deviceId: number) =>
    (await api.post<NoticeResponse>(`${managedPath(deviceId)}/safety/acknowledge`)).data,
  /** One safety alert with its text record; a POST, as the box records who opened it in Events. */
  openSafetyFinding: async ({ deviceId, alertId }: { deviceId: number; alertId: number }) =>
    (
      await api.post<{ alert: SafetyFindingDetail }>(
        `${managedPath(deviceId)}/safety/alerts/${String(alertId)}/open`,
      )
    ).data.alert,
  /** The alert's photo; a POST, as the box records every look in Events. */
  viewSafetyPhoto: async ({ deviceId, alertId }: { deviceId: number; alertId: number }) =>
    (
      await api.post<Blob>(
        `${managedPath(deviceId)}/safety/alerts/${String(alertId)}/photo`,
        undefined,
        { responseType: 'blob', timeout: LONG_TIMEOUT_MS },
      )
    ).data,
  /** Where the alert's player asks for its video, a range at a time; the box records the look in Events. */
  safetyVideoUrl: (deviceId: number, alertId: number) =>
    `${API_BASE}${managedPath(deviceId)}/safety/alerts/${String(alertId)}/video`,
  /** A video's transcript; the box records the look in Events. */
  safetyTranscript: async ({ deviceId, alertId }: { deviceId: number; alertId: number }) =>
    (
      await api.get<SafetyTranscript>(
        `${managedPath(deviceId)}/safety/alerts/${String(alertId)}/transcript`,
      )
    ).data,
  /** Reviewed, delete now: the photo or video goes from the box at once. */
  deleteSafetyPhoto: async ({ deviceId, alertId }: { deviceId: number; alertId: number }) =>
    (
      await api.delete<NoticeResponse>(
        `${managedPath(deviceId)}/safety/alerts/${String(alertId)}/photo`,
      )
    ).data,
  /** Marks alerts, all of them or none. */
  markSafetyFindings: async ({ ids, ...mark }: { ids: number[] } & SafetyMark) =>
    (await api.put<NoticeResponse>('/safety-alerts/marks', { ids, ...mark })).data,
  /** One alert, its text and its photo. */
  deleteSafetyFinding: async ({ deviceId, alertId }: { deviceId: number; alertId: number }) =>
    (await api.delete<NoticeResponse>(`${managedPath(deviceId)}/safety/alerts/${String(alertId)}`))
      .data,
  /** The handled ones among these; the box leaves a new one, or one with a photo. */
  clearSafetyFindings: async ({ deviceId, ids }: { deviceId: number; ids: number[] }) =>
    (await api.post<NoticeResponse>(`${managedPath(deviceId)}/safety/alerts/clear`, { ids })).data,
  /** Ends the phone's emergency bypass at its next check-in. */
  restoreFiltering: async (deviceId: number) =>
    (await api.post<NoticeResponse>(`${managedPath(deviceId)}/bypass/restore`)).data,
  /** Ends the phone's single-app mode at its next check-in (internal #716). */
  endSingleApp: async (deviceId: number) =>
    (await api.post<NoticeResponse>(`${managedPath(deviceId)}/single-app/end`)).data,
  /** Opens USB debugging for an hour, or closes it now (internal #549). */
  setDebugging: async ({ deviceId, on }: { deviceId: number; on: boolean }) =>
    (await api.put<NoticeResponse>(`${managedPath(deviceId)}/debugging`, { on })).data,
  /** The phone sends a fresh report within seconds, if it can be reached. */
  checkIn: async (deviceId: number) =>
    (await api.post<NoticeResponse>(`${managedPath(deviceId)}/check-in`)).data,
  /** The phone takes a fresh position and checks in with it. */
  locate: async (deviceId: number) =>
    (await api.post<NoticeResponse>(`${managedPath(deviceId)}/location/locate`)).data,
  /** A POST: the box records every look in Events. */
  viewLocation: async (deviceId: number) =>
    (await api.post<LocationView>(`${managedPath(deviceId)}/location/view`)).data,
  endScreenTimeOff: async (deviceId: number) =>
    (await api.delete<NoticeResponse>(`${managedPath(deviceId)}/screen-time-off`)).data,
  decideApps: async ({
    deviceId,
    decisions,
  }: {
    deviceId: number;
    decisions: { package: string; decision: AppDecision }[];
  }) =>
    (
      await api.post<NoticeResponse>(`${managedPath(deviceId)}/apps/decisions`, {
        decisions,
      })
    ).data,
  setApprovals: async ({ deviceId, on }: { deviceId: number; on: boolean }) =>
    (await api.put<NoticeResponse>(`${managedPath(deviceId)}/apps/approvals`, { on })).data,
  setBedtimeApps: async ({ deviceId, packages }: { deviceId: number; packages: string[] }) =>
    (await api.put<NoticeResponse>(`${managedPath(deviceId)}/bedtime-apps`, { packages })).data,
  /** Null minutes are no limit. Days left out, and apps not named, stay as
   *  they are. */
  changeLimits: async ({
    deviceId,
    days,
    apps,
  }: {
    deviceId: number;
    days?: (number | null)[];
    apps?: { package: string; minutes: number | null }[];
  }) =>
    (
      await api.patch<NoticeResponse>(`${managedPath(deviceId)}/limits`, {
        ...(days && { days: days.map((minutes) => ({ minutes })) }),
        ...(apps && { apps }),
      })
    ).data,
  takeBackTime: async ({ deviceId, extraId }: { deviceId: number; extraId: number }) =>
    (await api.delete<NoticeResponse>(`${managedPath(deviceId)}/extra-time/${String(extraId)}`))
      .data,
  addTime: async ({
    deviceId,
    pkg,
    minutes,
  }: {
    deviceId: number;
    pkg: string | null;
    minutes: number;
  }) =>
    (
      await api.post<NoticeResponse>(`${managedPath(deviceId)}/extra-time`, {
        package: pkg,
        minutes,
      })
    ).data,
  answerTimeRequest: async ({
    deviceId,
    requestId,
    minutes,
  }: {
    deviceId: number;
    requestId: number;
    minutes: number | null;
  }) =>
    (
      await api.post<NoticeResponse>(
        `${managedPath(deviceId)}/time-requests/${requestId}`,
        minutes === null ? { grant: false } : { grant: true, minutes },
      )
    ).data,
  /** Axios sets the multipart boundary itself when given FormData. */
  uploadApp: async (file: File) => {
    const form = new FormData();
    form.append('apk', file);
    return (
      await api.post<NoticeResponse>('/away-from-home/app', form, { timeout: LONG_TIMEOUT_MS })
    ).data;
  },
  removeApp: async () => (await api.delete<NoticeResponse>('/away-from-home/app')).data,
};

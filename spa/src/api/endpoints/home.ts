import { keepPreviousData, useQuery } from '@tanstack/react-query';

import { api } from '../client';
import type { DeviceRow, PendingDevice } from './devices';
import { metaKeys } from './meta';
import type { SharedPause } from './pause';
import type { ReportRow } from './report';
import type { NamedRef } from './users';
import type { YouTubeRequest } from './youtube';

/** A schedule in effect for a child right now. */
export interface ScheduleNow {
  id: number;
  name: string;
  /** It turns the whole internet off. */
  lockout_all: boolean;
  /** Null when it has no end in the next week. */
  until: string | null;
  /** A "Shift mode now" holds it on. */
  shifted: boolean;
  /** Only this one of a child's or group's devices has it on. */
  device: NamedRef | null;
}

/** Today's use on all of a child's managed phones. `minutes` null is no limit. */
export interface PhoneTimeToday {
  date: string;
  minutes: number | null;
  used: number;
  extra: number;
  /** Phones that may not count, so what is used isn't known. */
  not_counting: NamedRef[];
}

export interface ChildNow {
  id: number;
  name: string;
  pause: SharedPause;
  /** The one that says most first; those on one device alone come last. */
  schedules: ScheduleNow[];
  /** Their managed phones where bedtime and downtime are off, turned off
   *  on the phone itself with the parent code (internal #214). */
  phones_screen_time_off: { device_id: number; label: string; until: string }[];
  /** A managed phone of theirs, which takes "more time" for all of them. */
  phone_id: number | null;
  today: PhoneTimeToday | null;
}

/** An app on a child's phones that waits for a parent. */
export interface WaitingApp {
  /** A phone that has it; the decision covers all of the child's. */
  device_id: number;
  user_id: number;
  person: string;
  package: string;
  label: string;
  preloaded: boolean;
  first_seen_at: string;
}

export interface WaitingTimeRequest {
  id: number;
  device_id: number;
  user_id: number;
  person: string;
  /** The app asked for; null is the whole phone. */
  label: string | null;
  created_at: string;
}

export interface Home {
  children: ChildNow[];
  apps: WaitingApp[];
  time_requests: WaitingTimeRequest[];
  site_requests: ReportRow[];
  youtube_requests: YouTubeRequest[];
  /** Requests answered on an integration folder's own page, by folder. */
  folder_requests: Record<string, number>;
  new_devices: PendingDevice[];
  /** They lost their child or group, and nobody has said whose they are since. */
  without_owner: DeviceRow[];
  household_paused_at: string | null;
}

export type SearchKind =
  'person' | 'group' | 'device' | 'app' | 'site' | 'always_allowed' | 'category' | 'schedule';

export interface SearchResult {
  kind: SearchKind;
  /** An app's is the phone it is on. */
  id: number;
  label: string;
  /** Tells two of a name apart: a device's person, an app's phone. */
  detail: string | null;
}

/** Under /meta's key, so whatever refreshes the menu's marks refreshes Home. */
export const homeKeys = {
  view: [...metaKeys.all, 'home'] as const,
  search: (text: string) => ['search', text] as const,
};

const REFRESH_MS = 30_000;

export function useHomeQuery() {
  return useQuery({
    queryKey: homeKeys.view,
    queryFn: async () => (await api.get<Home>('/home')).data,
    refetchInterval: REFRESH_MS,
  });
}

export function useSearchQuery(text: string) {
  return useQuery({
    queryKey: homeKeys.search(text),
    queryFn: async () =>
      (await api.get<{ items: SearchResult[] }>('/search', { params: { q: text } })).data.items,
    enabled: text !== '',
    placeholderData: keepPreviousData,
  });
}

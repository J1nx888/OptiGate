import { useQuery } from '@tanstack/react-query';

import { api, LONG_TIMEOUT_MS } from '@/api/client';
import type { CuratedDevice } from '@/api/endpoints/curated';
import type { NoticeResponse } from '@/api/types';

/** Integrations > Discord API (integrations/discord/webapi.py). */

export interface DiscordPerson {
  id: number;
  display_name: string;
  /** Discord control is switched on for this person. */
  enabled: boolean;
  approved_servers: number;
  devices: CuratedDevice[];
  /** The Discord account the child connected; null when none. */
  account: DiscordAccount | null;
  /** The servers that account was seen in. */
  servers_in: DiscordServerIn[];
}

export interface DiscordAccount {
  name: string;
  connected_at: string | null;
  checked_at: string | null;
  /** Discord stopped accepting it: the child connects again. */
  reconnect_needed: boolean;
}

export interface DiscordServerIn {
  server_id: string;
  name: string | null;
  icon: string | null;
  age_restricted: boolean;
  /** Approved for this person. */
  approved: boolean;
  first_seen_at: string | null;
  /** When the account was first seen out of it; null while in it. */
  gone_since: string | null;
}

export interface DiscordServer {
  server_id: string;
  /** null: known only by its id. */
  name: string | null;
  icon: string | null;
  age_restricted: boolean;
  people: { id: number; display_name: string }[];
}

/** A child's ask for a server they were refused: Activity's own request
 *  on the refused join (`id` is its Activity row), listed here too. */
export interface DiscordRequest {
  id: number;
  server_id: string;
  /** null: known only by its id. */
  name: string | null;
  age_restricted: boolean;
  asked_at: string | null;
  requester: { user_id: number | null; device_id: number | null; name: string };
}

export interface DiscordView {
  enabled: boolean;
  credentials_set: boolean;
  bot_token_set: boolean;
  /** Entered at Discord as the application's OAuth2 redirect. */
  redirect_uri: string;
  people: DiscordPerson[];
  servers: DiscordServer[];
  requests: DiscordRequest[];
}

export const discordKeys = {
  view: ['integrations', 'discord'] as const,
};

const base = '/integrations/discord';
const enc = encodeURIComponent;

export function useDiscordQuery() {
  return useQuery({
    queryKey: discordKeys.view,
    queryFn: async () => (await api.get<DiscordView>(base)).data,
  });
}

export const discordApi = {
  setEnabled: async (enabled: boolean) =>
    (await api.put<NoticeResponse>(`${base}/enabled`, { enabled })).data,
  savePerson: async ({ userId, enabled }: { userId: number; enabled: boolean }) =>
    (await api.put<NoticeResponse>(`${base}/people/${userId}`, { enabled })).data,
  // These reach Discord server-side.
  approveInvite: async (input: { invite: string; user_ids: number[] }) =>
    (await api.post<NoticeResponse>(`${base}/servers/invite`, input, { timeout: LONG_TIMEOUT_MS }))
      .data,
  approveServer: async ({ serverId, userIds }: { serverId: string; userIds: number[] }) =>
    (
      await api.post<NoticeResponse>(
        `${base}/servers/${enc(serverId)}/approvals`,
        { user_ids: userIds },
        { timeout: LONG_TIMEOUT_MS },
      )
    ).data,
  // Reaches Discord server-side (revokes the token).
  disconnect: async (userId: number) =>
    (
      await api.delete<NoticeResponse>(`${base}/people/${userId}/account`, {
        timeout: LONG_TIMEOUT_MS,
      })
    ).data,
  setServerPeople: async ({ serverId, userIds }: { serverId: string; userIds: number[] }) =>
    (
      await api.put<NoticeResponse>(`${base}/servers/${enc(serverId)}/people`, {
        user_ids: userIds,
      })
    ).data,
  removeServer: async (serverId: string) =>
    (await api.delete<NoticeResponse>(`${base}/servers/${enc(serverId)}`)).data,
  decide: async ({ requestId, action }: { requestId: number; action: 'approve' | 'decline' }) =>
    (
      await api.post<NoticeResponse>(
        `${base}/requests/${requestId}/decision`,
        { action },
        { timeout: LONG_TIMEOUT_MS },
      )
    ).data,
  // The secret and the token travel in the body only.
  setCredentials: async (input: { client_id: string; client_secret: string }) =>
    (await api.put<NoticeResponse>(`${base}/credentials`, input)).data,
  removeCredentials: async () => (await api.delete<NoticeResponse>(`${base}/credentials`)).data,
  setBotToken: async (token: string) =>
    (await api.put<NoticeResponse>(`${base}/bot-token`, { token }, { timeout: LONG_TIMEOUT_MS }))
      .data,
  removeBotToken: async () => (await api.delete<NoticeResponse>(`${base}/bot-token`)).data,
};

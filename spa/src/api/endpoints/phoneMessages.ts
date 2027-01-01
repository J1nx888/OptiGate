import { useQuery } from '@tanstack/react-query';

import { api } from '../client';
import type { NoticeResponse } from '../types';

/** Where a message goes (internal #532): one phone, all of a person's phones, or every phone. */
export type MessageTarget =
  { kind: 'device'; id: number } | { kind: 'person'; id: number } | { kind: 'everyone' };

/** services/phone_messages.py's limits. */
export const MAX_MESSAGE_TEXT = 280;
export const MAX_MESSAGE_SENDER = 30;

/** sent: waiting for the phone; delivered: shown on it; opened: the child opened or dismissed it;
 *  blocked: the phone couldn't show it, its notifications are off. */
export type MessageState = 'sent' | 'delivered' | 'opened' | 'blocked';

export interface MessagePhone {
  device_id: number;
  label: string;
  state: MessageState;
  delivered_at: string | null;
  opened_at: string | null;
}

/** One sending: the same message to one or more phones. */
export interface SentMessage {
  /** The sending's own id: one per message sent, whatever its phones. */
  id: string;
  sender: string;
  text: string;
  sent_at: string;
  phones: MessagePhone[];
}

export interface MessageLog {
  messages: SentMessage[];
  /** How many phones a new message would reach; absent for one phone's log. */
  phones?: number;
}

function path(target: MessageTarget): string {
  switch (target.kind) {
    case 'device':
      return `/devices/${target.id}/managed/messages`;
    case 'person':
      return `/users/${target.id}/messages`;
    case 'everyone':
      return '/managed/messages';
  }
}

export const messageKeys = {
  all: ['phone-messages'] as const,
  log: (target: MessageTarget) => [...messageKeys.all, path(target)] as const,
};

/** The log changes as phones answer: refetched every so often while open. */
const LOG_REFRESH_MS = 15_000;

export function useMessageLogQuery(target: MessageTarget) {
  return useQuery({
    queryKey: messageKeys.log(target),
    queryFn: async () => (await api.get<MessageLog>(path(target))).data,
    // Nothing to watch where no phone can be reached (a person's hidden card).
    refetchInterval: (query) => (query.state.data?.phones === 0 ? false : LOG_REFRESH_MS),
  });
}

export const messagesApi = {
  send: async ({ target, sender, text }: { target: MessageTarget; sender: string; text: string }) =>
    (await api.post<NoticeResponse>(path(target), { sender, text })).data,
};

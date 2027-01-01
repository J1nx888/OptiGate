import { useQuery } from '@tanstack/react-query';

import { api } from '@/api/client';
import type { CuratedDevice } from '@/api/endpoints/curated';
import type { NoticeResponse } from '@/api/types';

/** Integrations > Amazon Kindle API (integrations/kindle/webapi.py). */

export interface KindlePerson {
  id: number;
  display_name: string;
  /** Their books are checked. */
  enabled: boolean;
  approved_books: number;
  devices: CuratedDevice[];
}

export interface KindleBook {
  asin: string;
  /** null: nobody gave it one. */
  title: string | null;
  people: { id: number; display_name: string }[];
}

/** A child's ask for a book they were refused: Activity's own request on
 *  the refusal (`id` is its Activity row), listed here too. */
export interface KindleRequest {
  id: number;
  asin: string | null;
  title: string | null;
  sample: boolean;
  asked_at: string | null;
  requester: { user_id: number | null; name: string };
}

export interface KindleView {
  enabled: boolean;
  people: KindlePerson[];
  books: KindleBook[];
  requests: KindleRequest[];
}

export interface PastedBook {
  asin: string;
  title: string | null;
}

export interface BookInput {
  link: string;
  title: string;
  user_ids: number[];
}

/** Kept in step with integrations/kindle/webapi.py and links.py. */
export const MAX_LINK_LENGTH = 2000;
export const MAX_TITLE_LENGTH = 200;

export const kindleKeys = {
  view: ['integrations', 'kindle'] as const,
  link: (link: string) => ['integrations', 'kindle', 'link', link] as const,
};

const base = '/integrations/kindle';
const enc = encodeURIComponent;

export function useKindleQuery() {
  return useQuery({
    queryKey: kindleKeys.view,
    queryFn: async () => (await api.get<KindleView>(base)).data,
  });
}

/** What a pasted link names. A link that names nothing yet isn't an error:
 *  adding it says what is wrong. */
export function usePastedBook(link: string) {
  return useQuery({
    queryKey: kindleKeys.link(link),
    queryFn: async () => (await api.post<PastedBook>(`${base}/link`, { link })).data,
    enabled: link !== '',
    retry: false,
    staleTime: Infinity,
  });
}

export const kindleApi = {
  setEnabled: async (enabled: boolean) =>
    (await api.put<NoticeResponse>(`${base}/enabled`, { enabled })).data,
  savePerson: async ({ userId, enabled }: { userId: number; enabled: boolean }) =>
    (await api.put<NoticeResponse>(`${base}/people/${userId}`, { enabled })).data,
  addBook: async (input: BookInput) =>
    (await api.post<NoticeResponse>(`${base}/books`, input)).data,
  editBook: async ({ asin, ...input }: { asin: string; title: string; user_ids: number[] }) =>
    (await api.put<NoticeResponse>(`${base}/books/${enc(asin)}`, input)).data,
  removeBook: async (asin: string) =>
    (await api.delete<NoticeResponse>(`${base}/books/${enc(asin)}`)).data,
  decide: async ({
    requestId,
    ...input
  }: {
    requestId: number;
    action: 'approve' | 'decline';
    title?: string;
  }) => (await api.post<NoticeResponse>(`${base}/requests/${requestId}/decision`, input)).data,
};

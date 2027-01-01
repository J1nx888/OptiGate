import { useQuery } from '@tanstack/react-query';

import { api } from '../client';

export type SiteVerdict =
  'allowed' | 'blocked' | 'blocked_now' | 'watch_page' | 'not_filtered' | 'unknown';

export type SiteCauseKind =
  'paused' | 'lockout' | 'needs_certificate' | 'domain' | 'category' | 'schedule' | 'safety_filter';

/** The rule behind an answer; `path` is an integration's own page. */
export interface SiteRule {
  kind:
    | 'schedule'
    | 'category'
    | 'site'
    | 'person'
    | 'device'
    | 'household'
    | 'filters'
    | 'integration';
  id: number | null;
  path: string | null;
}

/** What one or more of the person's devices do with the site now. */
export interface SiteAnswer {
  devices: string[];
  verdict: SiteVerdict;
  /** Why the answer isn't certain; null when it is. */
  unsure: 'no_address' | 'no_answer' | 'signing_in' | null;
  cause: { kind: SiteCauseKind; name: string; category: string } | null;
  until: string | null;
  /** On a site that opens but is decided page by page: how many of its own
   *  pages are allowed, or the integration that decides. */
  inside: { pages: number | null; service: string | null } | null;
  service: string | null;
  rule: SiteRule | null;
  /** What "Allow for" would change; null where no grant opens the site. */
  allow: AllowOffer | null;
}

/** What "Allow for" would change: the site's own rule, its always-allowed
 *  entry, or a new entry. In a group it is opened instead. `site` is the name
 *  that has to be allowed, which can be wider than the one asked about. */
export interface AllowOffer {
  how: 'site' | 'entry' | 'new' | 'group';
  id: number | null;
  site: string;
  /** The category that lists `site`, or ''. */
  category: string;
}

export interface SiteCheck {
  host: string;
  person: { id: number; name: string };
  enforced: boolean;
  answers: SiteAnswer[];
}

export interface SiteCheckInput {
  user: number;
  site: string;
}

export const siteCheckKeys = {
  all: ['site-check'] as const,
  /** For a save the DNS server can follow a minute or more later: it takes an
   *  answer away, where asking again would only bring the old one. */
  filtersSaved: ['filters-saved'] as const,
};

/** The DNS server follows a saved rule up to 11 seconds later: the controller
 *  writes the policy every 10 (--dns-policy-interval), and the DNS App looks
 *  for it every second. */
const REFRESH_MS = 15_000;

/** Whether a person can open a site now; `attempt` makes the same check ask
 *  again. An answer is only true for the moment, so none is kept, and one on
 *  screen is renewed. */
export function useSiteCheck(input: SiteCheckInput, attempt: number) {
  return useQuery({
    queryKey: [...siteCheckKeys.all, input, attempt],
    queryFn: async () => (await api.get<SiteCheck>('/site-check', { params: input })).data,
    gcTime: 0,
    retry: false,
    refetchInterval: REFRESH_MS,
    refetchOnWindowFocus: false,
  });
}

/** When a filter setting was last saved on this page; 0 before the first. */
export function useFiltersSavedAt() {
  return useQuery({
    queryKey: siteCheckKeys.filtersSaved,
    queryFn: () => Date.now(),
    initialData: 0,
    staleTime: Infinity,
  }).data;
}

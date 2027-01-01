import { useQuery } from '@tanstack/react-query';

import { api } from '../client';
import type { Notice, NoticeResponse } from '../types';

/** Why a list's rules are skipped (common/filterlist_parser.SKIP_REASONS), in the order the card lists them. */
export const SKIP_REASONS = [
  'cosmetic',
  'url_path',
  'page_context',
  'resource_type',
  'response_modifier',
  'client_tag',
  'cname_scope',
  'unknown_modifier',
  'bad_modifier',
  'bad_regex',
  'engine_regex',
  'include_local',
  'unknown_client',
] as const;

export type SkipReason = (typeof SKIP_REASONS)[number];

/** Whose custom answers apply (filter_lists.REWRITE_SCOPES): the household's own lists, or every list. */
export const REWRITE_SCOPES = ['own', 'all'] as const;

export type RewriteScope = (typeof REWRITE_SCOPES)[number];

/** One row of GET /filter-lists (dashboard/services/filter_lists.list_view). */
export interface FilterList {
  id: number;
  name: string;
  url: string | null;
  local: boolean;
  enabled: boolean;
  allowlist: boolean;
  builtin: boolean;
  rule_count: number;
  /** The sum of skipped_by. */
  skipped_count: number;
  /** Skipped lines by reason; a reason with none is left out. */
  skipped_by: Partial<Record<SkipReason, number>>;
  /** Lines a !#if condition left out; not counted as skipped. */
  excluded_count: number;
  last_synced_at: string | null;
  last_error: string | null;
}

export interface FilterListsResponse {
  items: FilterList[];
  update_requested_at: string | null;
  rewrite_scope: RewriteScope;
}

export interface NewFilterList {
  name: string;
  url: string;
  allowlist: boolean;
}

/** One list without an address, as the Custom rules editor edits it (GET /filter-lists/rules). */
export interface LocalRules {
  id: number;
  name: string;
  builtin: boolean;
  enabled: boolean;
  allowlist: boolean;
  rules_text: string;
  /** How many rules the text holds now, saved a moment ago or in a list that
   *  is off (unlike FilterList.rule_count, which waits for the controller). */
  rules: number;
}

export interface LocalRulesResponse {
  /** The household's Custom rules list first. */
  items: LocalRules[];
  max_kib: number;
  max_lines: number;
}

/** A line the DNS server won't apply: a skip reason, or 'excluded' (left out by an !#if). */
export interface RulesDiagnostic {
  number: number;
  text: string;
  reason: SkipReason | 'excluded';
}

/** What the controller makes of a list's text (dashboard/services/filter_lists.RulesCheck). */
export interface RulesCheck {
  lines: number;
  rules: number;
  skipped: number;
  skipped_by: Partial<Record<SkipReason, number>>;
  excluded: number;
  /** The first lines only; diagnostics_total says how many there are. */
  diagnostics: RulesDiagnostic[];
  diagnostics_total: number;
}

export interface SavedRules {
  notice: Notice;
  check: RulesCheck;
}

export const filterListKeys = {
  all: ['filter-lists'] as const,
  list: () => [...filterListKeys.all, 'list'] as const,
  rules: () => [...filterListKeys.all, 'rules'] as const,
};

export function useFilterListsQuery() {
  return useQuery({
    queryKey: filterListKeys.list(),
    queryFn: async () => (await api.get<FilterListsResponse>('/filter-lists')).data,
  });
}

export function useLocalRulesQuery() {
  return useQuery({
    queryKey: filterListKeys.rules(),
    queryFn: async () => (await api.get<LocalRulesResponse>('/filter-lists/rules')).data,
  });
}

export const filterListsApi = {
  add: async (input: NewFilterList) =>
    (await api.post<NoticeResponse>('/filter-lists', input)).data,
  setEnabled: async ({ id, enabled }: { id: number; enabled: boolean }) =>
    (await api.patch<NoticeResponse>(`/filter-lists/${String(id)}`, { enabled })).data,
  remove: async (id: number) =>
    (await api.delete<NoticeResponse>(`/filter-lists/${String(id)}`)).data,
  updateNow: async () => (await api.post<NoticeResponse>('/filter-lists/update', {})).data,
  setRewriteScope: async (scope: RewriteScope) =>
    (await api.put<NoticeResponse>('/filter-lists/rewrite-scope', { scope })).data,
  checkRules: async ({ listId, text }: { listId: number; text: string }) =>
    (
      await api.post<RulesCheck>('/filter-lists/rules/check', {
        list_id: listId,
        rules_text: text,
      })
    ).data,
  saveRules: async ({ listId, text }: { listId: number; text: string }) =>
    (await api.put<SavedRules>(`/filter-lists/${String(listId)}/rules`, { rules_text: text })).data,
};

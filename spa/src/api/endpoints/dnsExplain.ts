import { useQuery } from '@tanstack/react-query';

import { api } from '../client';

/** GET /dns/explain's types (dashboard/services/dns_explain.py, docs/features/check-a-name.md). */
export const EXPLAIN_QUERY_TYPES = ['A', 'AAAA', 'HTTPS', 'MX', 'TXT'] as const;
export type ExplainQueryType = (typeof EXPLAIN_QUERY_TYPES)[number];

export type ExplainKind =
  | 'allow'
  | 'bypass'
  | 'block'
  | 'nodata'
  | 'nxdomain'
  | 'servfail'
  | 'local'
  | 'safesearch'
  | 'refused'
  | 'rewrite';

export type ExplainRole =
  | 'decided'
  | 'also'
  | 'lifted'
  | 'spared'
  | 'exception'
  | 'overruled'
  | 'safesearch_off'
  | 'cancelled'
  | 'turned_off'
  | 'out_of_scope';

export type RuleFeature =
  | 'quarantine'
  | 'domains'
  | 'https_records'
  | 'integration'
  | 'integration_player'
  | 'category_scope'
  | 'doh_canary'
  | 'doh_providers'
  | 'always_allow'
  | 'freed';

/** A category or filter list by id, with its name now (null when it is gone). */
export interface NamedRef {
  id: number;
  name: string | null;
}

export interface SourceLine {
  number: number;
  text: string;
}

export interface RuleItem {
  role: ExplainRole;
  source: 'rule';
  rule: number;
  action: 'deny' | 'nxdomain' | 'strip_https' | 'bypass';
  feature: RuleFeature;
  match: { kind: 'suffix' | 'exact' | 'regex'; value: string };
  report: string | null;
  block_page: boolean;
  qtypes: string[] | null;
}

export interface CategoryItem {
  role: ExplainRole;
  source: 'category';
  category: NamedRef;
  entry: string;
  regex: boolean;
}

interface ListItemBase {
  role: ExplainRole;
  list: NamedRef;
  /** The list whose $badfilter cancelled this rule, or whose exception turned its custom answer off. */
  by_list?: NamedRef;
  version: number;
  lines: SourceLine[];
  lines_status: 'found' | 'changed' | 'unavailable';
}

export interface ListEntryItem extends ListItemBase {
  source: 'list_entry';
  entry: string;
  flags: { exact: boolean; allow: boolean; important: boolean; badfilter: boolean };
}

/** A rule's options (common/filterlist_parser.RULE_KEYS), as Check a name names them. */
export type RuleOption =
  'dnstype' | 'denyallow' | 'to' | 'client' | 'ipaddress' | 'rewrite' | 'badfilter';

export interface ListLineItem extends ListItemBase {
  source: 'list_line';
  line: number;
  /** The rule's pattern: a regex, or for a rule with options the name or address it is for. */
  text: string;
  /** The rule's options, in RULE_KEYS order; empty for a rule without any. */
  options: RuleOption[];
}

export interface LocalNameItem {
  role: ExplainRole;
  source: 'local_name';
  entry: string;
}

export interface SafeSearchItem {
  role: ExplainRole;
  source: 'safesearch';
  engine: string;
  host: string;
}

export type ExplainItem =
  RuleItem | CategoryItem | ListEntryItem | ListLineItem | LocalNameItem | SafeSearchItem;

export interface DnsExplanation {
  name: string;
  qtype: ExplainQueryType;
  client: {
    ip: string | null;
    unknown: boolean;
    device_id: number | null;
    device_name: string | null;
  };
  policy_version: string | null;
  decision: {
    kind: ExplainKind;
    step: number;
    reason: string | null;
    block_page: boolean;
    category: NamedRef | null;
    list: NamedRef | null;
    address: string | null;
    target: string | null;
    /** A filter list's custom answer: "TYPE value" for each record of the query's type. */
    records: string[];
  };
  items: ExplainItem[];
  truncated: number;
}

/** Who the name is checked for: a device (at its address now), an IPv4 address, or "unknown". */
export type ExplainWho = { device: number } | { client: string };

export interface ExplainInput {
  name: string;
  qtype: ExplainQueryType;
  who: ExplainWho;
}

export const dnsExplainKeys = {
  all: ['dns-explain'] as const,
};

export const dnsExplainApi = {
  explain: async ({ name, qtype, who }: ExplainInput) =>
    (await api.get<DnsExplanation>('/dns/explain', { params: { name, qtype, ...who } })).data,
};

/** The DNS server's explanation for one check; `attempt` makes the same check ask again.
 *  Never retried: a failed check shows its error. Never kept once nothing shows it: a check opened
 *  again asks again rather than showing an answer from before a rule changed. */
export function useDnsExplanation(input: ExplainInput, attempt: number) {
  return useQuery({
    queryKey: [...dnsExplainKeys.all, input, attempt],
    queryFn: () => dnsExplainApi.explain(input),
    gcTime: 0,
    retry: false,
    refetchOnWindowFocus: false,
  });
}

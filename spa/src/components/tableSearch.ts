/** The client-side filter boxes' search syntax (owner request 2026-10-02):
 *
 *  - words all have to match, each in any column: `arp_stall 172.16.0.1`
 *  - `OR` (capitals, or `|`) between words gives either: `.200 OR .201`
 *  - double quotes keep a phrase together: `"send counter"`
 *  - a leading `-` leaves rows out: `-reconcile`
 *
 *  Case-insensitive; plain text with none of these works as before, except
 *  that its words no longer have to be next to each other. */

interface Term {
  text: string;
  exclude: boolean;
}

/** OR of groups; each group is an AND of terms. */
export type SearchQuery = Term[][];

export function parseSearch(input: string): SearchQuery {
  const groups: SearchQuery = [];
  let current: Term[] = [];
  // A quoted phrase (optionally after "-"), or a run of non-space characters.
  const tokens = input.match(/-?"[^"]*"?|\S+/g) ?? [];
  for (const token of tokens) {
    if (token === 'OR' || token === '|') {
      if (current.length) groups.push(current);
      current = [];
      continue;
    }
    const exclude = token.startsWith('-') && token.length > 1;
    const text = (exclude ? token.slice(1) : token).replace(/^"|"$/g, '').trim().toLowerCase();
    if (text) current.push({ text, exclude });
  }
  if (current.length) groups.push(current);
  return groups;
}

/** Whether a row (the text of each of its searchable columns) matches.
 *  An empty query matches everything. */
export function matchesSearch(query: SearchQuery, fields: string[]): boolean {
  if (!query.length) return true;
  const lower = fields.map((f) => f.toLowerCase());
  const has = (text: string) => lower.some((f) => f.includes(text));
  return query.some((group) => group.every((term) => has(term.text) !== term.exclude));
}

/** What the shared page layout asks of every integration's own text, so
 *  shared code never names one. */
type PageKey =
  | 'title'
  | 'page.summary'
  | 'page.off'
  | 'page.approved'
  | 'page.add'
  | 'page.turn_on'
  | 'page.turn_off'
  | 'page.child_off'
  | 'page.not_ready';

export type PageText = (key: PageKey, options?: Record<string, unknown>) => string;

/** What the question before the household's switch asks of an integration
 *  that checks a site's own pages. */
type SwitchKey =
  | 'turn_on.title'
  | 'turn_on.body'
  | 'turn_on.people_none'
  | 'turn_on.people'
  | 'turn_on.others'
  | 'turn_off.title'
  | 'turn_off.body'
  | 'turn_off.unchecked'
  | 'turn_off.kept';

export type SwitchText = (key: SwitchKey, options?: Record<string, unknown>) => string;

/** What the form for more searches today asks of it. */
type MoreSearchesKey =
  'people.more_body' | 'people.more_count' | 'people.more_range' | 'people.more_confirm';

export type MoreSearchesText = (key: MoreSearchesKey, options?: Record<string, unknown>) => string;

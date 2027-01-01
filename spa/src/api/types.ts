/** A server notice (the internal planning notes, section 3a). */
export interface Notice {
  code: string;
  text: string;
  params: Record<string, string | number>;
  level: 'success' | 'warning' | 'error';
  /** A second sentence with its own code ("Usually takes effect…"). */
  followup?: Notice;
}

export interface NoticeResponse {
  notice: Notice;
}

export interface PageInfo {
  page: number;
  per_page: number;
  total: number;
  total_pages: number;
  per_page_options: number[];
}

export interface Paginated<T> {
  items: T[];
  page: PageInfo;
}

/** The Everyone + users/groups/devices selection (services/access.py). */
export interface AccessSelection {
  is_global: boolean;
  user_ids: number[];
  group_ids: number[];
  device_ids: number[];
}

/** How long one chart bar is (services/time_range.py). */
export type PeriodUnit = '5min' | 'hour' | 'day';

/** The period a page shows, resolved by the server into one exact window
 *  (internal #254). `range` is a preset key ("24h") or "custom"; `from` and `to`
 *  are the window's ends as wall-clock times in the household zone, the
 *  shape a datetime-local field takes. */
export interface TimePeriod {
  range: string;
  start: string;
  end: string;
  from: string;
  to: string;
  unit: PeriodUnit;
  /** Why a custom range was refused (the default preset is shown instead). */
  error: Notice | null;
  presets: string[];
  /** The preset shown when none is chosen. */
  default: string;
  max_custom_days: number;
}

/** One bar of a chart over a period. `partial`: the first or last bar,
 *  shorter than its unit. */
export interface ChartBar {
  start: string;
  end: string;
  partial: boolean;
}

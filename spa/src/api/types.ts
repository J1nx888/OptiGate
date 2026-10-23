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

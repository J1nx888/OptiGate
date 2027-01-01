import type { FieldValues } from 'react-hook-form';

import type { ShowInput } from '@/api/endpoints/users';

/** The fields that say which Crunchyroll show to approve: one already on
 *  record, or a new one by its URL and name. */
export interface ShowFieldValues extends FieldValues {
  existing_series_id: string | null;
  url: string;
  name: string;
}

export const NO_SHOW: ShowFieldValues = { existing_series_id: null, url: '', name: '' };

/** The fields' names, for useServerFieldErrors. */
export const SHOW_FIELD_NAMES = ['existing_series_id', 'url', 'name'] as const;

/** What the server takes: the picked show, else the pasted one. */
export function showInput(values: ShowFieldValues): ShowInput {
  return values.existing_series_id
    ? { existing_series_id: values.existing_series_id }
    : { url: values.url, name: values.name };
}

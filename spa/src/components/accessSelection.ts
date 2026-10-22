import type { AccessSelection } from '@/api/types';

/** Nothing selected -- the starting value for an AccessSelector. (Its own
 *  module: a component file may only export components, for fast refresh.) */
export const EMPTY_ACCESS: AccessSelection = {
  is_global: false,
  user_ids: [],
  group_ids: [],
  device_ids: [],
};

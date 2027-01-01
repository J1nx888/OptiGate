import type { SiteRule } from '@/api/endpoints/siteCheck';

import { rulesSectionPath } from '../sections';

/** The page where the rule behind an answer is changed. */
export function rulePath({ kind, id, path }: SiteRule): string {
  switch (kind) {
    case 'schedule':
      return `/schedules/${String(id)}`;
    case 'category':
      return `/categories/${String(id)}`;
    case 'site':
      return `/domains/${String(id)}`;
    case 'person':
      return `/users/${String(id)}`;
    case 'device':
      return `/devices/${String(id)}`;
    case 'household':
      return '/devices';
    case 'filters':
      return rulesSectionPath('filter-lists');
    case 'integration':
      return `/${path ?? 'integrations'}`;
  }
}

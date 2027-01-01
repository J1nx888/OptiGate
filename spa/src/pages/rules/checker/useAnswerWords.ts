import type { TFunction } from 'i18next';
import { useTranslation } from 'react-i18next';

import type { SiteAnswer, SiteCheck } from '@/api/endpoints/siteCheck';
import { formatUntil } from '@/datetime/format';
import { useHouseholdZone } from '@/datetime/useHouseholdZone';

export interface AnswerWords {
  /** Said before the answer, when it isn't certain. */
  unsure: string | null;
  short: string;
  why: string;
}

/** Yes or no, and why, as a parent reads it. */
export function useAnswerWords() {
  const { t } = useTranslation('rules');
  const zone = useHouseholdZone();
  return (check: SiteCheck, answer: SiteAnswer): AnswerWords => {
    const { name } = check.person;
    return {
      unsure: unsureOf(t, check, answer),
      short: shortOf(t, answer),
      why:
        answer.cause === null
          ? openWhy(t, answer, name)
          : blockedWhy(t, answer, name, answer.until && formatUntil(answer.until, zone)),
    };
  };
}

type T = TFunction<'rules'>;

function unsureOf(t: T, check: SiteCheck, answer: SiteAnswer): string | null {
  if (!check.enforced) return t('check.unsure.not_running');
  return answer.unsure === 'signing_in' ? t('check.unsure.signing_in') : null;
}

function shortOf(t: T, { verdict, inside }: SiteAnswer): string {
  if (inside === null) return t(`check.short.${verdict}`);
  return inside.service === null ? t('check.short.pages') : t('check.short.approved');
}

function openWhy(t: T, { verdict, inside, service, unsure }: SiteAnswer, name: string): string {
  switch (verdict) {
    case 'unknown':
      return unsure === 'no_address' ? t('check.why.no_address') : t('check.why.no_answer');
    case 'not_filtered':
      return t('check.why.not_filtered');
    case 'watch_page':
      return t('check.why.watch_page', { service, name });
    default:
      if (inside === null) return t('check.why.allowed', { name });
      return inside.pages === null
        ? t('check.why.approved', { service: inside.service, name })
        : t('check.why.pages', { count: inside.pages });
  }
}

function blockedWhy(
  t: T,
  { cause, rule, service }: SiteAnswer,
  name: string,
  until: string | null,
): string {
  const when = until ? 'until' : 'open_ended';
  switch (cause?.kind) {
    case 'schedule':
      return t(`check.why.schedule.${when}`, {
        category: cause.category,
        schedule: cause.name,
        until,
      });
    case 'lockout':
      return t(`check.why.lockout.${when}`, { schedule: cause.name, until });
    case 'category':
      return t('check.why.category', { category: cause.category });
    case 'paused':
      if (rule?.kind === 'person') return t('check.why.paused_person', { name });
      return rule?.kind === 'device'
        ? t('check.why.paused_device')
        : t('check.why.paused_household');
    case 'needs_certificate':
      return t('check.why.needs_certificate');
    case 'domain':
      return t('check.why.domain', { name });
    default:
      return service === null
        ? t('check.why.lists')
        : t('check.why.integration', { service, name });
  }
}

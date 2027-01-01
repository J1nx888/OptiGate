import { useTranslation } from 'react-i18next';

import { allowlistApi } from '@/api/endpoints/allowlist';
import { domainsApi } from '@/api/endpoints/domains';
import type { AllowOffer, SiteCheck } from '@/api/endpoints/siteCheck';
import type { AccessSelection } from '@/api/types';
import { EMPTY_ACCESS } from '@/components/accessSelection';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';
import { DOMAIN_INVALIDATE } from '@/pages/domains/shared';

const withPerson = (access: AccessSelection, person: number): AccessSelection => ({
  ...access,
  user_ids: [...new Set([...access.user_ids, person])],
});

/** Gives the person the site and changes nothing for anyone else: a rule is
 *  read just before it is saved, so everyone already on it stays. */
async function allow({ offer, person }: { offer: AllowOffer; person: number }) {
  if (offer.id === null) {
    return allowlistApi.create({
      pattern: offer.site,
      is_regex: false,
      note: '',
      group: '',
      access: withPerson(EMPTY_ACCESS, person),
    });
  }
  const rule = offer.how === 'site' ? domainsApi : allowlistApi;
  const { access } = await rule.detail(offer.id);
  return rule.setAccess({ id: offer.id, access: withPerson(access, person) });
}

/** "Allow for <child>": asks first where it reaches further than the answer
 *  says, then checks the site again. */
export function useAllowFor(check: SiteCheck) {
  const { t } = useTranslation('rules');
  const confirm = useConfirm();
  const save = useActionMutation({ mutationFn: allow, invalidate: DOMAIN_INVALIDATE });
  const { host, person } = check;

  /** What the button's own words don't say; null when they say it all. */
  const reach = ({ how, site, category }: AllowOffer): string | null => {
    const { name } = person;
    if (how === 'site')
      return site === host ? null : t('check.allow_whole_site', { site, host, name });
    return site === host
      ? t('check.allow_always', { site, name })
      : t('check.allow_wider', { site, host, name, category });
  };

  const start = async (offer: AllowOffer) => {
    const body = reach(offer);
    const confirmed =
      body === null ||
      (await confirm({
        title: t('check.allow_title', { site: offer.site, name: person.name }),
        body,
        confirmLabel: t('check.allow', { name: person.name }),
        destructive: false,
      }));
    if (confirmed) save.mutate({ offer, person: person.id });
  };

  return { start: (offer: AllowOffer) => void start(offer), isPending: save.isPending };
}

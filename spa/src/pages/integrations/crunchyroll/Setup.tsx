import { useTranslation } from 'react-i18next';

import {
  CRUNCHYROLL_INVALIDATE,
  crunchyrollApi,
  type CrunchyrollView,
  type RequiredDomain,
} from '@/api/endpoints/integrations';
import { AppLink } from '@/components/AppLink';
import { PatternText } from '@/components/PatternText';
import { Hint } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { sentences } from '@/pages/devices/sentences';
import { ListRow, ListRows } from '@/components/rows/ListRow';
import { ChangeRow } from '@/components/rows/ChangeRow';

import { SetupCard } from '../layout/SetupCard';
import { useCrunchyrollText } from './text';
import { useConfirmCrunchyroll } from './useConfirmCrunchyroll';

/** What it changes, the sites it needs, and the integration's own switch. */
export function Setup({ view }: { view: CrunchyrollView }) {
  const { t } = useTranslation('integrations');
  const text = useCrunchyrollText();
  const confirmCrunchyroll = useConfirmCrunchyroll();
  const setEnabled = useActionMutation({
    mutationFn: crunchyrollApi.setEnabled,
    invalidate: CRUNCHYROLL_INVALIDATE,
  });
  const askSwitch = async () => {
    if (await confirmCrunchyroll(view, !view.enabled)) setEnabled.mutate(!view.enabled);
  };
  return (
    <SetupCard
      text={text}
      enabled={view.enabled}
      approved={view.series.length}
      busy={setEnabled.isPending}
      onSwitch={() => void askSwitch()}
      effects={[
        t('crunchyroll.setup.effect_people'),
        t('crunchyroll.setup.effect_others'),
        t('crunchyroll.setup.effect_devices'),
        t('crunchyroll.setup.effect_rules'),
      ]}
    >
      {view.enabled && <SitesRow sites={view.required_domains} />}
    </SetupCard>
  );
}

/** The sites its pages and videos need, which every device gets. */
function SitesRow({ sites }: { sites: RequiredDomain[] }) {
  const { t } = useTranslation(['integrations', 'common']);
  const allowed = sites.filter((site) => site.mode !== 'bump').length;
  return (
    <ChangeRow
      title={t('crunchyroll.sites.title')}
      action={t('crunchyroll.sites.see')}
      state={
        allowed === sites.length
          ? t('crunchyroll.sites.all_allowed', { count: allowed })
          : t('crunchyroll.sites.some_allowed', { allowed, count: sites.length })
      }
    >
      <Hint>{t('crunchyroll.sites.hint')}</Hint>
      <ListRows label={t('crunchyroll.sites.title')}>
        {sites.map((site) => (
          <ListRow
            key={site.id}
            hint={sentences([
              site.note,
              t(site.mode === 'bump' ? 'crunchyroll.sites.by_page' : 'crunchyroll.sites.allowed'),
            ])}
            actions={
              <AppLink to={`/domains/${String(site.id)}`}>{t('common:actions.manage')}</AppLink>
            }
          >
            <PatternText display={site.pattern_display} isRegex={site.is_regex} />
          </ListRow>
        ))}
      </ListRows>
    </ChangeRow>
  );
}

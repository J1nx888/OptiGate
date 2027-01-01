import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import { Trans, useTranslation } from 'react-i18next';

import type { HealthView } from '@/api/endpoints/health';
import { AppLink } from '@/components/AppLink';
import { StatusChip } from '@/components/badges';
import { Hint, SectionCard } from '@/components/SectionCard';
import { Timestamp } from '@/components/Timestamp';

import { CardTitle } from './CardTitle';

/** The categories that download their list, and the ones holding no
 *  downloaded domain: a restore empties every list and asks the controller
 *  to download them again (internal #356). */
export function CategoryListsCard({ lists }: { lists: HealthView['category_lists'] }) {
  const { t } = useTranslation('health');
  const full = lists.empty.length === 0;
  return (
    <SectionCard
      title={
        <CardTitle title={t('category_lists.title')} subtitle={t('category_lists.subtitle')} />
      }
    >
      <Stack direction="row" spacing={1} sx={{ alignItems: 'center', flexWrap: 'wrap' }}>
        <StatusChip
          tone={full ? 'allowed' : 'pending'}
          label={full ? t('category_lists.full') : t('category_lists.gaps')}
        />
        <Typography variant="body2">
          {lists.subscriptions === 0
            ? t('category_lists.none')
            : full
              ? t('category_lists.all_hold', { count: lists.subscriptions })
              : t('category_lists.empty', { count: lists.empty.length })}
        </Typography>
      </Stack>
      {!full && (
        <Typography variant="body2" component="ul" sx={{ my: 0 }}>
          {lists.empty.map((name) => (
            <li key={name}>{name}</li>
          ))}
        </Typography>
      )}
      {lists.download_requested_at !== null && (
        <Typography variant="body2">
          {t('category_lists.requested')} <Timestamp value={lists.download_requested_at} />
        </Typography>
      )}
      <Hint>
        <Trans
          t={t}
          i18nKey="category_lists.about"
          components={{ categories: <AppLink to="/categories" /> }}
        />
      </Hint>
    </SectionCard>
  );
}

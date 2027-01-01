import Stack from '@mui/material/Stack';
import { useTranslation } from 'react-i18next';
import { useLocation, useSearchParams } from 'react-router';

import { type OriginKind, useOrigin } from '@/api/endpoints/lookups';

import { AppLink } from './AppLink';

const ORIGIN_PATH: Record<OriginKind, (id: number) => string> = {
  user: (id) => `/users/${id}`,
  group: (id) => `/groups/${id}`,
  device: (id) => `/devices/${id}`,
  schedule: (id) => `/schedules/${id}`,
  category: (id) => `/categories/${id}`,
  domain: (id) => `/domains/${id}`,
  allowlist_group: (id) => `/allowlist-groups/${id}`,
  allowlist: (id) => `/allowlist/${id}`,
};

/** "← Back to user Alex · All children" (internal #133). The destination URL is
 *  always built here from a validated kind + id, never taken from the query. */
export function BackLink({ listPath, listLabel }: { listPath: string; listLabel: string }) {
  const { t } = useTranslation('nav');
  const { pathname } = useLocation();
  const [params] = useSearchParams();
  const origin = useOrigin(params.get('from')).data;
  const target = origin ? ORIGIN_PATH[origin.kind](origin.id) : null;
  return (
    <Stack direction="row" spacing={1} sx={{ mb: 1 }}>
      {/* A link back to this same page is ignored, like the classic back link. */}
      {origin && target && target !== pathname && (
        <>
          <AppLink to={target}>
            {t('back.to', { noun: t(`back.nouns.${origin.kind}`), name: origin.name })}
          </AppLink>
          <span aria-hidden>·</span>
        </>
      )}
      <AppLink to={listPath}>{t('back.all', { label: listLabel })}</AppLink>
    </Stack>
  );
}

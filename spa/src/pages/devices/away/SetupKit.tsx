import Stack from '@mui/material/Stack';
import { useTranslation } from 'react-i18next';

import { SETUP_GUIDE, SETUP_KIT_PATH } from '@/api/endpoints/awayFromHome';
import { AppLink } from '@/components/AppLink';
import { DownloadButton } from '@/components/DownloadButton';
import { Hint } from '@/components/SectionCard';

/** The phone setup kit and its guide (docs/features/phone-setup.md); the
 *  kit holds the uploaded app, so without one there is only the guide. The
 *  guide itself leaves its own link out. */
export function SetupKitLinks({ appReady, guide = true }: { appReady: boolean; guide?: boolean }) {
  const { t } = useTranslation('away');
  return (
    <Stack spacing={0.5} sx={{ alignItems: 'flex-start' }}>
      {appReady ? (
        <DownloadButton href={SETUP_KIT_PATH} label={t('kit.download')} />
      ) : (
        <Hint>{t('kit.no_app')}</Hint>
      )}
      {guide && <AppLink to={SETUP_GUIDE}>{t('kit.guide')}</AppLink>}
    </Stack>
  );
}

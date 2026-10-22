import Box from '@mui/material/Box';
import Link from '@mui/material/Link';
import Typography from '@mui/material/Typography';
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { AppLink } from '@/components/AppLink';
import { Hint, SectionCard } from '@/components/SectionCard';

/** Google's pages the steps point at. Kept here, not in the translation
 *  file, so a translator can't change where a link goes. */
const GOOGLE = {
  console: 'https://console.cloud.google.com/',
  library: 'https://console.cloud.google.com/apis/library',
  credentials: 'https://console.cloud.google.com/apis/credentials',
  enabled: 'https://console.cloud.google.com/apis/dashboard',
  guide: 'https://developers.google.com/youtube/registering_an_application',
  quota: 'https://developers.google.com/youtube/v3/determine_quota_cost',
} as const;

function External({ href, children }: { href: string; children: ReactNode }) {
  return (
    <Link href={href} target="_blank" rel="noopener noreferrer">
      {children}
    </Link>
  );
}

function Steps({ children }: { children: ReactNode }) {
  return (
    <Box component="ol" sx={{ m: 0, pl: 3, '& li': { mb: 0.75 } }}>
      {children}
    </Box>
  );
}

function Points({ children }: { children: ReactNode }) {
  return (
    <Box component="ul" sx={{ m: 0, pl: 3, '& li': { mb: 0.75 } }}>
      {children}
    </Box>
  );
}

/** Integrations → YouTube → "How to get an API key": the same steps as
 *  docs/features/youtube-api-key.md, where the admin needs them. Keep
 *  the two in step. */
export function YouTubeKeyHelpPage() {
  const { t } = useTranslation('integrations');
  return (
    <>
      <Box sx={{ mb: 1 }}>
        <AppLink to="/integrations/youtube">{t('youtube.key_help.back')}</AppLink>
      </Box>
      <SectionCard title={t('youtube.key_help.title')}>
        <Typography>{t('youtube.key_help.intro')}</Typography>
        <Points>
          <li>{t('youtube.key_help.uses.approve')}</li>
          <li>{t('youtube.key_help.uses.sync')}</li>
          <li>{t('youtube.key_help.uses.lookup')}</li>
          <li>{t('youtube.key_help.uses.search')}</li>
        </Points>
        <Typography>{t('youtube.key_help.plays_free')}</Typography>
        <Typography>{t('youtube.key_help.cost')}</Typography>
        <Hint>
          {t('youtube.key_help.reference')}{' '}
          <External href={GOOGLE.guide}>{t('youtube.key_help.reference_link')}</External>
        </Hint>
      </SectionCard>

      <SectionCard title={t('youtube.key_help.step1.title')}>
        <Hint>{t('youtube.key_help.step1.hint')}</Hint>
        <Steps>
          <li>
            {t('youtube.key_help.step1.open')}{' '}
            <External href={GOOGLE.console}>{t('youtube.key_help.links.console')}</External>
          </li>
          <li>{t('youtube.key_help.step1.picker')}</li>
          <li>{t('youtube.key_help.step1.name')}</li>
          <li>{t('youtube.key_help.step1.create')}</li>
        </Steps>
      </SectionCard>

      <SectionCard title={t('youtube.key_help.step2.title')}>
        <Steps>
          <li>
            {t('youtube.key_help.step2.open')}{' '}
            <External href={GOOGLE.library}>{t('youtube.key_help.links.library')}</External>
          </li>
          <li>{t('youtube.key_help.step2.search')}</li>
          <li>{t('youtube.key_help.step2.enable')}</li>
        </Steps>
        <Hint>{t('youtube.key_help.step2.hint')}</Hint>
      </SectionCard>

      <SectionCard title={t('youtube.key_help.step3.title')}>
        <Steps>
          <li>
            {t('youtube.key_help.step3.open')}{' '}
            <External href={GOOGLE.credentials}>{t('youtube.key_help.links.credentials')}</External>
          </li>
          <li>{t('youtube.key_help.step3.create')}</li>
          <li>{t('youtube.key_help.step3.copy')}</li>
        </Steps>
        <Hint>{t('youtube.key_help.step3.hint')}</Hint>
      </SectionCard>

      <SectionCard title={t('youtube.key_help.step4.title')}>
        <Hint>{t('youtube.key_help.step4.hint')}</Hint>
        <Steps>
          <li>{t('youtube.key_help.step4.open')}</li>
          <li>{t('youtube.key_help.step4.api')}</li>
          <li>{t('youtube.key_help.step4.application')}</li>
          <li>{t('youtube.key_help.step4.save')}</li>
        </Steps>
      </SectionCard>

      <SectionCard title={t('youtube.key_help.step5.title')}>
        <Steps>
          <li>
            {t('youtube.key_help.step5.open')}{' '}
            <AppLink to="/integrations/youtube">{t('youtube.key_help.step5.open_link')}</AppLink>
          </li>
          <li>{t('youtube.key_help.step5.paste')}</li>
          <li>{t('youtube.key_help.step5.result')}</li>
        </Steps>
      </SectionCard>

      <SectionCard title={t('youtube.key_help.rejected.title')}>
        <Hint>{t('youtube.key_help.rejected.hint')}</Hint>
        <Points>
          <li>{t('youtube.key_help.rejected.not_enabled')}</li>
          <li>{t('youtube.key_help.rejected.too_soon')}</li>
          <li>{t('youtube.key_help.rejected.wrong_api')}</li>
          <li>{t('youtube.key_help.rejected.ip')}</li>
        </Points>
      </SectionCard>

      <SectionCard title={t('youtube.key_help.safe.title')}>
        <Points>
          <li>{t('youtube.key_help.safe.hidden')}</li>
          <li>{t('youtube.key_help.safe.backup')}</li>
          <li>{t('youtube.key_help.safe.share')}</li>
          <li>{t('youtube.key_help.safe.replace')}</li>
        </Points>
      </SectionCard>

      <SectionCard title={t('youtube.key_help.usage.title')}>
        <Points>
          <li>{t('youtube.key_help.usage.optigate')}</li>
          <li>
            {t('youtube.key_help.usage.google')}{' '}
            <External href={GOOGLE.enabled}>{t('youtube.key_help.links.enabled')}</External>
          </li>
          <li>
            {t('youtube.key_help.usage.allowance')}{' '}
            <External href={GOOGLE.quota}>{t('youtube.key_help.links.quota')}</External>
          </li>
        </Points>
      </SectionCard>
    </>
  );
}

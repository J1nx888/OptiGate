import Box from '@mui/material/Box';
import Link from '@mui/material/Link';
import Typography from '@mui/material/Typography';
import type { ReactNode } from 'react';

import { AppLink } from '@/components/AppLink';
import { Points, Steps } from '@/components/HelpLists';
import { Hint, SectionCard } from '@/components/SectionCard';

import { useTwitchText } from './text';

/** Twitch's pages the steps point at. Kept here, not in text.json, so a
 *  translator can't change where a link goes. */
const TWITCH = {
  console: 'https://dev.twitch.tv/console',
  guide: 'https://dev.twitch.tv/docs/authentication/register-app/',
  security: 'https://www.twitch.tv/settings/security',
} as const;

const BACK = '/integrations/twitch';

function External({ href, children }: { href: string; children: ReactNode }) {
  return (
    <Link href={href} target="_blank" rel="noopener noreferrer">
      {children}
    </Link>
  );
}

/** Integrations > Twitch > "How to get a Client ID and secret": the same
 *  steps as integrations/twitch/docs/setup.md, where the admin needs
 *  them. Keep the two in step. */
export function TwitchSetupHelpPage() {
  const t = useTwitchText();
  return (
    <>
      <Box sx={{ mb: 1 }}>
        <AppLink to={BACK}>{t('setup_help.back')}</AppLink>
      </Box>
      <SectionCard title={t('setup_help.title')}>
        <Typography>{t('setup_help.intro')}</Typography>
        <Points>
          <li>{t('setup_help.uses.approve')}</li>
          <li>{t('setup_help.uses.poll')}</li>
          <li>{t('setup_help.uses.refresh')}</li>
          <li>{t('setup_help.uses.search')}</li>
        </Points>
        <Typography>{t('setup_help.plays_free')}</Typography>
        <Typography>{t('setup_help.cost')}</Typography>
        <Hint>
          {t('setup_help.reference')}{' '}
          <External href={TWITCH.guide}>{t('setup_help.reference_link')}</External>
        </Hint>
      </SectionCard>

      <SectionCard title={t('setup_help.before.title')}>
        <Points>
          <li>{t('setup_help.before.account')}</li>
          <li>
            {t('setup_help.before.two_factor')}{' '}
            <External href={TWITCH.security}>{t('setup_help.before.two_factor_link')}</External>
          </li>
          <li>{t('setup_help.before.time')}</li>
        </Points>
      </SectionCard>

      <SectionCard title={t('setup_help.step1.title')}>
        <Steps>
          <li>
            {t('setup_help.step1.open')}{' '}
            <External href={TWITCH.console}>{t('setup_help.step1.open_link')}</External>
          </li>
          <li>{t('setup_help.step1.register')}</li>
          <li>{t('setup_help.step1.name')}</li>
          <li>{t('setup_help.step1.redirect')}</li>
          <li>{t('setup_help.step1.category')}</li>
          <li>{t('setup_help.step1.client_type')}</li>
          <li>{t('setup_help.step1.create')}</li>
        </Steps>
      </SectionCard>

      <SectionCard title={t('setup_help.step2.title')}>
        <Steps>
          <li>{t('setup_help.step2.manage')}</li>
          <li>{t('setup_help.step2.client_id')}</li>
          <li>{t('setup_help.step2.secret')}</li>
        </Steps>
        <Hint>{t('setup_help.step2.hint')}</Hint>
      </SectionCard>

      <SectionCard title={t('setup_help.step3.title')}>
        <Steps>
          <li>
            {t('setup_help.step3.open')}{' '}
            <AppLink to={BACK}>{t('setup_help.step3.open_link')}</AppLink>
          </li>
          <li>{t('setup_help.step3.paste')}</li>
          <li>{t('setup_help.step3.result')}</li>
          <li>{t('setup_help.step3.turn_on')}</li>
        </Steps>
      </SectionCard>

      <SectionCard title={t('setup_help.rejected.title')}>
        <Hint>{t('setup_help.rejected.hint')}</Hint>
        <Points>
          <li>{t('setup_help.rejected.new_secret')}</li>
          <li>{t('setup_help.rejected.other_app')}</li>
          <li>{t('setup_help.rejected.copying')}</li>
          <li>{t('setup_help.rejected.deleted')}</li>
        </Points>
      </SectionCard>

      <SectionCard title={t('setup_help.safe.title')}>
        <Points>
          <li>{t('setup_help.safe.hidden')}</li>
          <li>{t('setup_help.safe.backup')}</li>
          <li>{t('setup_help.safe.replace')}</li>
          <li>{t('setup_help.safe.remove')}</li>
        </Points>
      </SectionCard>

      <SectionCard title={t('setup_help.know.title')}>
        <Points>
          <li>{t('setup_help.know.labels')}</li>
          <li>{t('setup_help.know.chat')}</li>
          <li>{t('setup_help.know.bump')}</li>
          <li>{t('setup_help.know.apps')}</li>
        </Points>
      </SectionCard>
    </>
  );
}

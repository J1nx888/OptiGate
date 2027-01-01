import Box from '@mui/material/Box';
import Link from '@mui/material/Link';
import Typography from '@mui/material/Typography';

import { AppLink } from '@/components/AppLink';
import { Points, Steps } from '@/components/HelpLists';
import { Hint, SectionCard } from '@/components/SectionCard';

import { useDiscordQuery } from './api';
import { RedirectAddress } from './RedirectAddress';
import { useDiscordText } from './text';

/** Discord's page the steps point at. Kept here, not in text.json, so a
 *  translator can't change where a link goes. */
const PORTAL = 'https://discord.com/developers/applications';
const BACK = '/integrations/discord';

/** Integrations > Discord > "How to set up the Discord application" (GH
 *  #140 step B7b; mockup approved 2026-11-27): the same steps as
 *  integrations/discord/docs/setup.md, where the admin needs them. Keep the
 *  two in step. The redirect address is this household's own. */
export function DiscordSetupHelpPage() {
  const t = useDiscordText();
  const view = useDiscordQuery();
  return (
    <>
      <Box sx={{ mb: 1 }}>
        <AppLink to={BACK}>{t('setup_help.back')}</AppLink>
      </Box>
      <SectionCard title={t('setup_help.title')}>
        <Typography>{t('setup_help.intro')}</Typography>
        <Points>
          <li>{t('setup_help.uses.credentials')}</li>
          <li>{t('setup_help.uses.bot')}</li>
        </Points>
        <Hint>{t('setup_help.free')}</Hint>
      </SectionCard>

      <SectionCard title={t('setup_help.step1.title')}>
        <Steps>
          <li>
            {t('setup_help.step1.open')}{' '}
            <Link href={PORTAL} target="_blank" rel="noopener noreferrer">
              {t('setup_help.step1.open_link')}
            </Link>
          </li>
          <li>{t('setup_help.step1.create')}</li>
        </Steps>
      </SectionCard>

      <SectionCard title={t('setup_help.step2.title')}>
        <Steps>
          <li>
            {t('setup_help.step2.redirect')}
            {view.data && <RedirectAddress address={view.data.redirect_uri} />}
          </li>
          <li>{t('setup_help.step2.client_id')}</li>
          <li>{t('setup_help.step2.secret')}</li>
        </Steps>
        <Hint>{t('setup_help.step2.hint')}</Hint>
      </SectionCard>

      <SectionCard title={t('setup_help.step3.title')}>
        <Steps>
          <li>{t('setup_help.step3.public')}</li>
          <li>{t('setup_help.step3.token')}</li>
        </Steps>
      </SectionCard>

      <SectionCard title={t('setup_help.step4.title')}>
        <Steps>
          <li>
            {t('setup_help.step4.paste')}{' '}
            <AppLink to={BACK}>{t('setup_help.step4.open_link')}</AppLink>
          </li>
          <li>{t('setup_help.step4.people')}</li>
        </Steps>
      </SectionCard>

      <SectionCard title={t('setup_help.devices.title')}>
        <Points>
          <li>{t('setup_help.devices.chrome')}</li>
          <li>{t('setup_help.devices.app')}</li>
          <li>{t('setup_help.devices.unchecked')}</li>
          <li>{t('setup_help.devices.schedules')}</li>
          <li>{t('setup_help.devices.schedule_category')}</li>
        </Points>
      </SectionCard>
    </>
  );
}

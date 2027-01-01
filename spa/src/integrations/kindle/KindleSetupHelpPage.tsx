import Box from '@mui/material/Box';
import Typography from '@mui/material/Typography';

import { AppLink } from '@/components/AppLink';
import { Points, Steps } from '@/components/HelpLists';
import { Hint, SectionCard } from '@/components/SectionCard';

import { useKindleText } from './text';

import { ExternalLink } from './ExternalLink';
import { LIBRARY, STORE } from './links';

const BACK = '/integrations/kindle';

/** Integrations > Amazon Kindle > "How to set up Amazon Kindle" (mockup
 *  approved 2026-11-30): the same steps as integrations/kindle/docs/setup.md,
 *  where the admin needs them. Keep the two in step. */
export function KindleSetupHelpPage() {
  const t = useKindleText();
  return (
    <>
      <Box sx={{ mb: 1 }}>
        <AppLink to={BACK}>{t('setup_help.back')}</AppLink>
      </Box>
      <SectionCard title={t('setup_help.title')}>
        <Typography>{t('setup_help.intro')}</Typography>
        <Hint>{t('setup_help.nothing_given')}</Hint>
      </SectionCard>

      <SectionCard title={t('setup_help.step1.title')}>
        <Steps>
          <li>{t('setup_help.step1.turn_on')}</li>
          <li>{t('setup_help.step1.people')}</li>
        </Steps>
      </SectionCard>

      <SectionCard title={t('setup_help.step2.title')}>
        <Steps>
          <li>
            {t('setup_help.step2.find')}{' '}
            <ExternalLink href={LIBRARY}>{t('setup_help.step2.library_link')}</ExternalLink>
          </li>
          <li>
            {t('setup_help.step2.shop')}{' '}
            <ExternalLink href={STORE}>{t('setup_help.step2.store_link')}</ExternalLink>
          </li>
          <li>{t('setup_help.step2.paste')}</li>
          <li>{t('setup_help.step2.check')}</li>
          <li>{t('setup_help.step2.add')}</li>
        </Steps>
        <Hint>{t('setup_help.step2.hint')}</Hint>
      </SectionCard>

      <SectionCard title={t('setup_help.step3.title')}>
        <Steps>
          <li>{t('setup_help.step3.open')}</li>
          <li>{t('setup_help.step3.sign_in')}</li>
          <li>{t('setup_help.step3.ask')}</li>
        </Steps>
      </SectionCard>

      <SectionCard title={t('setup_help.notes.title')}>
        <Points>
          <li>{t('setup_help.notes.app')}</li>
          <li>{t('setup_help.notes.unchecked')}</li>
          <li>{t('setup_help.notes.library')}</li>
          <li>{t('setup_help.notes.refused')}</li>
          <li>{t('setup_help.notes.loaded')}</li>
          <li>{t('setup_help.notes.schedules')}</li>
        </Points>
      </SectionCard>
    </>
  );
}

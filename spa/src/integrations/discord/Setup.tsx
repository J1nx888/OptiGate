import Box from '@mui/material/Box';

import { AppLink } from '@/components/AppLink';
import { Hint } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { SetupCard } from '@/pages/integrations/layout/SetupCard';
import { useConfirmIntegration } from '@/pages/integrations/layout/useConfirmIntegration';
import { ChangeRow } from '@/components/rows/ChangeRow';

import { discordApi, discordKeys, type DiscordView } from './api';
import { BotTokenForm } from './BotTokenForm';
import { CredentialsForm } from './CredentialsForm';
import { RedirectAddress } from './RedirectAddress';
import { useDiscordText } from './text';

/** The Discord application's details, both optional, and the integration's
 *  own switch. */
export function Setup({ view }: { view: DiscordView }) {
  const t = useDiscordText();
  const confirmSwitch = useConfirmIntegration(t);
  const setEnabled = useActionMutation({
    mutationFn: discordApi.setEnabled,
    invalidate: [discordKeys.view],
  });
  const people = view.people.filter((person) => person.enabled).length;
  const askSwitch = async () => {
    if (await confirmSwitch(!view.enabled, people)) setEnabled.mutate(!view.enabled);
  };
  return (
    <SetupCard
      text={t}
      enabled={view.enabled}
      approved={view.servers.length}
      busy={setEnabled.isPending}
      onSwitch={() => void askSwitch()}
      effects={[
        t('setup.effect_joins'),
        t('setup.effect_browser'),
        t('setup.effect_unchecked'),
        t('setup.effect_others'),
      ]}
    >
      <ChangeRow
        title={t('setup.details')}
        state={t(view.credentials_set ? 'setup.saved' : 'setup.no_details')}
      >
        <Box sx={{ mb: 1 }}>
          <AppLink to="/integrations/discord/setup">{t('setup.help_link')}</AppLink>
        </Box>
        <RedirectAddress address={view.redirect_uri} />
        <CredentialsForm set={view.credentials_set} />
      </ChangeRow>
      <ChangeRow
        title={t('setup.bot_token')}
        state={t(view.bot_token_set ? 'setup.saved' : 'setup.no_bot_token')}
      >
        <Hint>{t('setup.bot_token_hint')}</Hint>
        <BotTokenForm set={view.bot_token_set} />
      </ChangeRow>
    </SetupCard>
  );
}

import Box from '@mui/material/Box';
import Button from '@mui/material/Button';

import { Hint } from '@/components/SectionCard';
import { Timestamp } from '@/components/Timestamp';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';
import { ListRow, ListRows } from '@/components/rows/ListRow';

import { discordApi, discordKeys, type DiscordPerson, type DiscordServerIn } from './api';
import { ServerName } from './ServerName';
import { useServerTitle } from './serverTitle';
import { useDiscordText } from './text';

/** The Discord account a child connected and the servers it is in, or was
 *  (internal #140 step B6, design "Servers already joined (O3)"). A server they
 *  are in can't be blocked (capture D14), so the list only shows it. */
export function Account({ person }: { person: DiscordPerson }) {
  const t = useDiscordText();
  const { account, display_name: name } = person;
  if (!account) return <Hint>{t('accounts.how_to_connect')}</Hint>;
  return (
    <>
      <Hint component="div">
        {t('accounts.connected', { name: account.name })} {t('accounts.checked')}{' '}
        <Timestamp value={account.checked_at} />
      </Hint>
      {account.reconnect_needed && <Hint>{t('accounts.reconnect')}</Hint>}
      {person.servers_in.length > 0 ? (
        <ListRows label={t('accounts.title', { name })}>
          {[...person.servers_in].sort(byNeed).map((server) => (
            <JoinedServer key={server.server_id} server={server} person={person} />
          ))}
        </ListRows>
      ) : (
        <Hint>{t('accounts.none')}</Hint>
      )}
      <Hint>{t('accounts.hint')}</Hint>
      <DisconnectButton person={person} />
    </>
  );
}

/** What a parent may want to act on first: in without an approval, then in
 *  with one, then left. */
const need = (server: DiscordServerIn) => {
  if (server.gone_since) return 2;
  return server.approved ? 1 : 0;
};

const byNeed = (a: DiscordServerIn, b: DiscordServerIn) => need(a) - need(b);

function JoinedServer({ server, person }: { server: DiscordServerIn; person: DiscordPerson }) {
  const t = useDiscordText();
  const title = useServerTitle()(server);
  const approve = useActionMutation({
    mutationFn: discordApi.approveServer,
    invalidate: [discordKeys.view],
  });
  const hint = () => {
    if (server.gone_since) {
      return (
        <>
          {t('accounts.left_on')} <Timestamp value={server.gone_since} />
          {server.approved && `. ${t('accounts.approval_kept')}`}
        </>
      );
    }
    return (
      <>
        {t(server.approved ? 'accounts.approved' : 'accounts.not_approved')}{' '}
        {t('accounts.in_since')} <Timestamp value={server.first_seen_at} />
      </>
    );
  };
  return (
    <ListRow
      hint={hint()}
      actions={
        !server.approved &&
        !server.gone_since && (
          <Button
            size="small"
            variant="outlined"
            disabled={approve.isPending}
            aria-label={t('accounts.approve_for', { title, name: person.display_name })}
            onClick={() => {
              approve.mutate({ serverId: server.server_id, userIds: [person.id] });
            }}
          >
            {t('servers.approve')}
          </Button>
        )
      }
    >
      <ServerName server={server} />
    </ListRow>
  );
}

function DisconnectButton({ person }: { person: DiscordPerson }) {
  const t = useDiscordText();
  const confirm = useConfirm();
  const disconnect = useActionMutation({
    mutationFn: discordApi.disconnect,
    invalidate: [discordKeys.view],
  });
  const { display_name: name } = person;
  const ask = async () => {
    const ok = await confirm({
      title: t('accounts.disconnect_title', { name }),
      body: t('accounts.disconnect_body'),
      confirmLabel: t('accounts.disconnect'),
      destructive: true,
    });
    if (ok) disconnect.mutate(person.id);
  };
  return (
    <Box sx={{ mt: 1 }}>
      <Button
        size="small"
        color="error"
        disabled={disconnect.isPending}
        aria-label={t('accounts.disconnect_for', { name })}
        onClick={() => void ask()}
      >
        {t('accounts.disconnect_account')}
      </Button>
    </Box>
  );
}

import Stack from '@mui/material/Stack';

import { StatusChip } from '@/components/badges';
import { ItemLink } from '@/components/ItemLink';

import { useServerTitle } from './serverTitle';
import { useDiscordText } from './text';

interface NamedServer {
  name: string | null;
  server_id: string;
  age_restricted: boolean;
}

/** A server's name, linked to it in Discord (the registry's admin link:
 *  it opens only for an admin who is a member of the server), with
 *  Discord's own age mark. */
export function ServerName({ server }: { server: NamedServer }) {
  const t = useDiscordText();
  const title = useServerTitle();
  return (
    <Stack direction="row" useFlexGap sx={{ flexWrap: 'wrap', alignItems: 'center', gap: 1 }}>
      <span>
        <ItemLink integration="discord" kind="server" id={server.server_id}>
          {title(server)}
        </ItemLink>
      </span>
      {server.age_restricted && <StatusChip tone="blocked" label={t('servers.age_restricted')} />}
    </Stack>
  );
}

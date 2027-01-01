import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import { useState } from 'react';

import { PeopleChoice } from '@/components/PeopleChoice';
import { Hint } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';

import { discordApi, discordKeys, type DiscordPerson } from './api';
import { useDiscordText } from './text';

/** Approves the server of a pasted invite, before a child tries it. */
export function AddForm({ people, onDone }: { people: DiscordPerson[]; onDone: () => void }) {
  const t = useDiscordText();
  const [invite, setInvite] = useState('');
  const [chosen, setChosen] = useState<Set<number>>(new Set());
  const approve = useActionMutation({
    mutationFn: discordApi.approveInvite,
    invalidate: [discordKeys.view],
    onSuccess: onDone,
  });
  return (
    <Stack
      component="form"
      spacing={1}
      aria-label={t('page.add')}
      onSubmit={(e) => {
        e.preventDefault();
        approve.mutate({ invite, user_ids: [...chosen] });
      }}
    >
      <Hint>{t('servers.hint')}</Hint>
      <TextField
        size="small"
        autoComplete="off"
        label={t('servers.invite')}
        placeholder={t('servers.invite_placeholder')}
        value={invite}
        onChange={(e) => {
          setInvite(e.target.value);
        }}
      />
      <Hint>{t('servers.for_whom')}</Hint>
      <PeopleChoice
        label={t('servers.for_whom')}
        people={people}
        chosen={chosen}
        onChange={setChosen}
      />
      <Box>
        <Button
          type="submit"
          variant="contained"
          disabled={!invite.trim() || chosen.size === 0 || approve.isPending}
        >
          {t('servers.approve')}
        </Button>
      </Box>
    </Stack>
  );
}

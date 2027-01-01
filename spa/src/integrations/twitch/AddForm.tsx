import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import { useState } from 'react';

import type { AccessSelection } from '@/api/types';
import { AccessSelector } from '@/components/AccessSelector';
import { EMPTY_ACCESS } from '@/components/accessSelection';
import { Hint } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';

import { twitchApi, twitchKeys } from './api';
import { useTwitchText } from './text';

/** Pastes a channel's name or link and either approves it for the children
 *  chosen or blocks it for the whole household. A channel OptiGate already
 *  knows is blocked without asking Twitch. */
export function AddForm({ canApprove, onDone }: { canApprove: boolean; onDone: () => void }) {
  const t = useTwitchText();
  const confirm = useConfirm();
  const [channel, setChannel] = useState('');
  const [access, setAccess] = useState<AccessSelection>(EMPTY_ACCESS);
  const [missing, setMissing] = useState(false);
  const done = { invalidate: [twitchKeys.view], onSuccess: onDone };
  const add = useActionMutation({ mutationFn: twitchApi.addChannel, ...done });
  const block = useActionMutation({ mutationFn: twitchApi.blockChannel, ...done });
  const busy = add.isPending || block.isPending;

  /** Whether something was pasted; says so when not. */
  const pasted = () => {
    const given = channel.trim() !== '';
    setMissing(!given);
    return given;
  };
  const askBlock = async () => {
    if (!pasted()) return;
    const agreed = await confirm({
      body: t('approve.confirm_block', { target: channel.trim() }),
      confirmLabel: t('approve.block'),
      destructive: true,
    });
    if (agreed) block.mutate({ channel });
  };
  return (
    <Stack
      component="form"
      noValidate
      spacing={2}
      aria-label={t('page.add')}
      onSubmit={(e) => {
        e.preventDefault();
        if (pasted()) add.mutate({ channel, access });
      }}
    >
      <TextField
        label={t('approve.input')}
        value={channel}
        error={missing}
        helperText={missing && t('approve.missing')}
        onChange={(e) => {
          setChannel(e.target.value);
          setMissing(false);
        }}
      />
      <AccessSelector variant="allow" value={access} onChange={setAccess} />
      <Hint>{t('approve.hint')}</Hint>
      <Hint>{t('approve.chat_overlay')}</Hint>
      {!canApprove && <Hint>{t('approve.needs_key')}</Hint>}
      <Stack direction="row" spacing={1} useFlexGap sx={{ flexWrap: 'wrap' }}>
        <Button type="submit" variant="contained" disabled={!canApprove || busy}>
          {t('approve.submit')}
        </Button>
        <Button color="error" disabled={busy} onClick={() => void askBlock()}>
          {t('approve.block')}
        </Button>
      </Stack>
    </Stack>
  );
}

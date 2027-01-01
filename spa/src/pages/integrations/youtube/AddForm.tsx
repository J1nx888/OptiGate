import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import ToggleButton from '@mui/material/ToggleButton';
import ToggleButtonGroup from '@mui/material/ToggleButtonGroup';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import { type ChannelContent, youtubeApi, youtubeKeys } from '@/api/endpoints/youtube';
import type { AccessSelection } from '@/api/types';
import { AccessSelector } from '@/components/AccessSelector';
import { EMPTY_ACCESS } from '@/components/accessSelection';
import { Hint } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';

import { ContentSelect } from './ContentSelect';

type TargetKind = 'channel' | 'video';
const KINDS: readonly TargetKind[] = ['channel', 'video'];

/** Pastes a channel or video and either approves it (for the children
 *  chosen, and for a channel: its videos, its Shorts or both) or blocks it
 *  for the whole household. Blocking needs no key. */
export function AddForm({ canApprove, onDone }: { canApprove: boolean; onDone: () => void }) {
  const { t } = useTranslation('integrations');
  const confirm = useConfirm();
  const [kind, setKind] = useState<TargetKind>('channel');
  const [text, setText] = useState('');
  const [content, setContent] = useState<ChannelContent>('videos');
  const [access, setAccess] = useState<AccessSelection>(EMPTY_ACCESS);
  const [missing, setMissing] = useState(false);

  const addChannel = useActionMutation({
    mutationFn: youtubeApi.addChannel,
    invalidate: [youtubeKeys.view],
    onSuccess: onDone,
  });
  const addVideo = useActionMutation({
    mutationFn: youtubeApi.addVideo,
    invalidate: [youtubeKeys.view],
    onSuccess: onDone,
  });
  const block = useActionMutation({
    mutationFn: youtubeApi.block,
    invalidate: [youtubeKeys.view],
    onSuccess: onDone,
  });

  const pending = addChannel.isPending || addVideo.isPending || block.isPending;
  /** Whether something was pasted; says so when not. */
  const pasted = () => {
    const given = text.trim() !== '';
    setMissing(!given);
    return given;
  };

  const askBlock = async () => {
    if (!pasted()) return;
    const agreed = await confirm({
      body: t('youtube.approve.confirm_block', { target: text.trim() }),
      confirmLabel: t('youtube.approve.block'),
      destructive: true,
    });

    if (agreed) block.mutate({ kind, target: text });
  };

  return (
    <Stack
      component="form"
      noValidate
      spacing={2}
      aria-label={t('youtube.page.add')}
      onSubmit={(e) => {
        e.preventDefault();
        if (!pasted()) return;
        if (kind === 'channel') addChannel.mutate({ channel: text, access, content });
        else addVideo.mutate({ video: text, access });
      }}
    >
      <ToggleButtonGroup
        exclusive
        size="small"
        value={kind}
        aria-label={t('youtube.approve.kind')}
        onChange={(_e, value: TargetKind | null) => {
          if (value) setKind(value);
        }}
      >
        {KINDS.map((value) => (
          <ToggleButton key={value} value={value}>
            {t(`youtube.approve.${value}`)}
          </ToggleButton>
        ))}
      </ToggleButtonGroup>

      <TextField
        label={
          kind === 'channel' ? t('youtube.approve.channel_input') : t('youtube.approve.video_input')
        }
        placeholder={t('page.paste')}
        value={text}
        error={missing}
        helperText={missing && t('page.paste_missing')}
        onChange={(e) => {
          setText(e.target.value);
          setMissing(false);
        }}
      />

      {kind === 'channel' && (
        <div>
          <ContentSelect
            value={content}
            onChange={setContent}
            label={t('youtube.approve.content')}
            showLabel
          />
        </div>
      )}

      <AccessSelector variant="allow" value={access} onChange={setAccess} />
      <Hint>{t('youtube.approve.hint')}</Hint>
      {!canApprove && <Hint>{t('youtube.approve.needs_key')}</Hint>}

      <Stack direction="row" spacing={1} useFlexGap sx={{ flexWrap: 'wrap' }}>
        <Button type="submit" variant="contained" disabled={!canApprove || pending}>
          {t('youtube.approve.submit')}
        </Button>
        <Button
          color="error"
          disabled={pending}
          onClick={() => {
            void askBlock();
          }}
        >
          {t('youtube.approve.block')}
        </Button>
      </Stack>
    </Stack>
  );
}

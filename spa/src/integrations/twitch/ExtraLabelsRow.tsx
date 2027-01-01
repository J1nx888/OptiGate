import Button from '@mui/material/Button';
import MenuItem from '@mui/material/MenuItem';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import { useState } from 'react';

import { Hint } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useStateWhile } from '@/hooks/useStateWhile';
import { sentences } from '@/pages/devices/sentences';
import { ChangeRow } from '@/components/rows/ChangeRow';

import {
  twitchApi,
  type TwitchChannel,
  twitchKeys,
  type TwitchLabel,
  type TwitchPerson,
} from './api';
import { labelNames } from './labels';
import { LabelTicks } from './LabelTicks';
import { useTwitchText } from './text';

interface ExtraLabelsProps {
  channel: TwitchChannel;
  labels: TwitchLabel[];
  people: TwitchPerson[];
}

/** Labels one child may watch on this channel though they are refused
 *  elsewhere. */
export function ExtraLabelsRow({ channel, labels, people }: ExtraLabelsProps) {
  const t = useTwitchText();
  const { label_exceptions: exceptions, display_name: title } = channel;
  return (
    <ChangeRow
      title={t('channels.exceptions')}
      what={t('channels.exceptions_for', { title })}
      state={
        exceptions.length === 0
          ? t('channels.exceptions_none')
          : sentences(
              exceptions.map((exception) =>
                t('channels.exception_line', {
                  name: exception.name,
                  labels: labelNames(exception.labels, labels),
                }),
              ),
            )
      }
    >
      <ExtraLabelsForm channel={channel} labels={labels} people={people} />
    </ChangeRow>
  );
}

function ExtraLabelsForm({ channel, labels, people }: ExtraLabelsProps) {
  const t = useTwitchText();
  const save = useActionMutation({
    mutationFn: twitchApi.setLabelExceptions,
    invalidate: [twitchKeys.view],
  });
  const [userId, setUserId] = useState(channel.label_exceptions[0]?.user_id);
  const stored = channel.label_exceptions.find((e) => e.user_id === userId)?.labels ?? [];
  const [lifted, setLifted] = useStateWhile<ReadonlySet<string>>(
    JSON.stringify([userId, stored]),
    new Set(stored),
  );
  const child = people.find((person) => person.id === userId);
  return (
    <Stack spacing={1.5} sx={{ alignItems: 'flex-start' }}>
      <Hint>{t('channels.exceptions_body')}</Hint>
      <TextField
        select
        size="small"
        label={t('channels.exceptions_person')}
        value={userId === undefined ? '' : String(userId)}
        onChange={(e) => {
          setUserId(Number(e.target.value));
        }}
        sx={{ minWidth: 220 }}
      >
        {people.map((person) => (
          <MenuItem key={person.id} value={String(person.id)}>
            {person.display_name}
          </MenuItem>
        ))}
      </TextField>
      {child && (
        <LabelTicks
          labels={labels}
          ticked={lifted}
          onChange={setLifted}
          always={{
            ids: child.labels,
            text: (label) => t('channels.exceptions_allowed', { label, name: child.display_name }),
          }}
        />
      )}
      <Button
        variant="contained"
        size="small"
        disabled={!child || save.isPending}
        onClick={() => {
          if (!child) return;
          save.mutate({
            id: channel.channel_id,
            userId: child.id,
            labels: labels
              .map((label) => label.id)
              .filter((id) => lifted.has(id) && !child.labels.includes(id)),
          });
        }}
      >
        {t('channels.save')}
      </Button>
    </Stack>
  );
}

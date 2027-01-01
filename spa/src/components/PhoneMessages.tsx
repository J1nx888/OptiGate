import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import Chip from '@mui/material/Chip';
import List from '@mui/material/List';
import ListItem from '@mui/material/ListItem';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import Typography from '@mui/material/Typography';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import {
  MAX_MESSAGE_SENDER,
  MAX_MESSAGE_TEXT,
  type MessageState,
  type MessageTarget,
  messageKeys,
  messagesApi,
  type SentMessage,
  useMessageLogQuery,
} from '@/api/endpoints/phoneMessages';
import { Hint, SectionCard } from '@/components/SectionCard';
import { Timestamp } from '@/components/Timestamp';
import { useUnsavedText } from '@/components/unsavedText';
import { useActionMutation } from '@/hooks/useActionMutation';
import { rememberedSender, rememberSender } from '@/stores/messageSender';

/** The quick messages a parent can start from (owner's choice, internal #532). */
const QUICK = ['dinner', 'come_home', 'call_me', 'bedtime'] as const;

/** How many sendings the log shows before "Show all". */
const LOG_SHOWN = 5;

const STATE_COLOR: Record<MessageState, 'default' | 'info' | 'success' | 'warning'> = {
  sent: 'default',
  delivered: 'info',
  opened: 'success',
  blocked: 'warning',
};

/** Send a message to a child's phones and see whether it arrived (GH
 *  #532). Remote OK. The sender's name is remembered in this browser. */
export function PhoneMessagesSection({ target, hint }: { target: MessageTarget; hint: string }) {
  const { t } = useTranslation('away');
  const log = useMessageLogQuery(target);
  const [sender, setSender] = useState(rememberedSender);
  const [text, setText] = useState('');
  const send = useActionMutation({
    mutationFn: messagesApi.send,
    invalidate: [messageKeys.all],
    onSuccess: (_result, sent) => {
      // The next message may be under way already.
      setText((now) => (now === sent.text ? '' : now));
    },
  });
  useUnsavedText(text.trim() !== '');
  const ready = sender.trim() !== '' && text.trim() !== '' && !send.isPending;

  const submit = () => {
    rememberSender(sender.trim());
    send.mutate({ target, sender: sender.trim(), text });
  };

  return (
    <Stack spacing={1.5}>
      <Hint>{hint}</Hint>
      <Stack direction="row" useFlexGap sx={{ flexWrap: 'wrap', gap: 1 }}>
        {QUICK.map((key) => (
          <Chip
            key={key}
            label={t(`messages.quick.${key}`)}
            onClick={() => {
              setText(t(`messages.quick.${key}`));
            }}
          />
        ))}
      </Stack>
      <TextField
        label={t('messages.text')}
        value={text}
        multiline
        minRows={2}
        slotProps={{ htmlInput: { maxLength: MAX_MESSAGE_TEXT } }}
        helperText={`${text.length} / ${MAX_MESSAGE_TEXT}`}
        onChange={(e) => {
          setText(e.target.value);
        }}
      />
      <Stack direction="row" useFlexGap sx={{ flexWrap: 'wrap', gap: 1, alignItems: 'flex-start' }}>
        <TextField
          label={t('messages.sender')}
          value={sender}
          size="small"
          helperText={t('messages.sender_hint')}
          slotProps={{ htmlInput: { maxLength: MAX_MESSAGE_SENDER } }}
          onChange={(e) => {
            setSender(e.target.value);
          }}
        />
        <Button variant="contained" disabled={!ready} onClick={submit}>
          {t('messages.send')}
        </Button>
      </Stack>
      {log.data && (
        <MessageLogList messages={log.data.messages} showPhones={target.kind !== 'device'} />
      )}
    </Stack>
  );
}

function MessageLogList({
  messages,
  showPhones,
}: {
  messages: SentMessage[];
  showPhones: boolean;
}) {
  const { t } = useTranslation('away');
  const [all, setAll] = useState(false);
  if (messages.length === 0) return <Hint>{t('messages.none')}</Hint>;
  const shown = all ? messages : messages.slice(0, LOG_SHOWN);

  return (
    <Box>
      <Typography variant="subtitle2" component="h4">
        {t('messages.log')}
      </Typography>
      <List dense disablePadding>
        {shown.map((m) => (
          <ListItem key={m.id} disableGutters sx={{ display: 'block' }}>
            <Typography variant="body2" sx={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>
              {m.text}
            </Typography>
            <Typography variant="caption" color="text.secondary" component="div">
              {t('messages.from', { sender: m.sender })} · <Timestamp value={m.sent_at} />
            </Typography>
            <Stack direction="row" useFlexGap sx={{ flexWrap: 'wrap', gap: 0.5, mt: 0.5 }}>
              {m.phones.map((p) => (
                <Chip
                  key={p.device_id}
                  size="small"
                  variant="outlined"
                  color={STATE_COLOR[p.state]}
                  label={
                    showPhones
                      ? `${p.label}: ${t(`messages.state.${p.state}`)}`
                      : t(`messages.state.${p.state}`)
                  }
                />
              ))}
            </Stack>
          </ListItem>
        ))}
      </List>
      {messages.length > LOG_SHOWN && (
        <Button
          size="small"
          onClick={() => {
            setAll(!all);
          }}
        >
          {t(all ? 'messages.show_fewer' : 'messages.show_all')}
        </Button>
      )}
    </Box>
  );
}

/** A person's page: hidden until they have a phone with the OptiGate app. */
export function PersonMessagesCard({ userId, name }: { userId: number; name: string }) {
  const { t } = useTranslation('away');
  const log = useMessageLogQuery({ kind: 'person', id: userId });
  if (!log.data?.phones) return null;

  return (
    <SectionCard title={t('messages.person_title', { name })}>
      <PhoneMessagesSection
        target={{ kind: 'person', id: userId }}
        hint={t('messages.person_hint', { name, count: log.data.phones })}
      />
    </SectionCard>
  );
}

/** Away from home: one message to every phone, e.g. "Dinner is ready". */
export function EveryoneMessagesCard() {
  const { t } = useTranslation('away');
  const log = useMessageLogQuery({ kind: 'everyone' });
  if (!log.data?.phones) return null;

  return (
    <SectionCard title={t('messages.everyone_title')}>
      <PhoneMessagesSection
        target={{ kind: 'everyone' }}
        hint={t('messages.everyone_hint', { count: log.data.phones })}
      />
    </SectionCard>
  );
}

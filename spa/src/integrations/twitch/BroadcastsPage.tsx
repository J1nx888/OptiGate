import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import MenuItem from '@mui/material/MenuItem';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import { useState } from 'react';

import { AppLink } from '@/components/AppLink';
import { QueryState } from '@/components/QueryState';
import { Hint, SectionCard } from '@/components/SectionCard';
import { Timestamp } from '@/components/Timestamp';

import { type TwitchBroadcastAge, useTwitchQuery, useWaitingBroadcasts } from './api';
import { BroadcastTable } from './BroadcastTable';
import { useRefreshBroadcasts } from './broadcastRefresh';
import { useTwitchText } from './text';

const BACK = '/integrations/twitch';
const AGES: { value: string; age: TwitchBroadcastAge; key: string }[] = [
  { value: '7', age: 7, key: 'broadcasts.age_7' },
  { value: '30', age: 30, key: 'broadcasts.age_30' },
  { value: 'all', age: null, key: 'broadcasts.age_all' },
];

/** Integrations > Twitch > Past broadcasts not approved yet (design "All channels
 *  at once: the bulk view"): every approved channel's past broadcasts not
 *  approved yet, from the daily read, so opening it asks Twitch nothing.
 *  It opens on the last 30 days: a channel can list years. */
export function BroadcastsPage() {
  const t = useTwitchText();
  const view = useTwitchQuery();
  const [channelId, setChannelId] = useState('');
  const [age, setAge] = useState('30');
  const days = AGES.find((a) => a.value === age)?.age ?? null;
  const query = useWaitingBroadcasts(channelId, days);
  const refresh = useRefreshBroadcasts({ quiet: false });
  return (
    <>
      <Box sx={{ mb: 1 }}>
        <AppLink to={BACK}>{t('broadcasts.back')}</AppLink>
      </Box>
      <QueryState query={query}>
        {(data) => (
          <SectionCard
            title={t('broadcasts.page_title', { count: data.broadcasts.length })}
            actions={
              <Button
                disabled={refresh.isPending}
                onClick={() => {
                  refresh.mutate(undefined);
                }}
              >
                {t('broadcasts.refresh')}
              </Button>
            }
          >
            <Hint>{t('broadcasts.page_intro')}</Hint>
            <Hint>
              {data.read_at ? (
                <>
                  {t('broadcasts.read_at')} <Timestamp value={data.read_at} />
                </>
              ) : (
                t('broadcasts.never_read')
              )}
            </Hint>
            <Stack direction="row" spacing={2} sx={{ flexWrap: 'wrap', rowGap: 2 }}>
              <TextField
                select
                size="small"
                label={t('broadcasts.channel_filter')}
                value={channelId}
                onChange={(e) => {
                  setChannelId(e.target.value);
                }}
                sx={{ minWidth: 200 }}
              >
                <MenuItem value="">{t('broadcasts.all_channels')}</MenuItem>
                {data.channels.map((c) => (
                  <MenuItem key={c.channel_id} value={c.channel_id}>
                    {c.display_name}
                  </MenuItem>
                ))}
              </TextField>
              <TextField
                select
                size="small"
                label={t('broadcasts.age_filter')}
                value={age}
                onChange={(e) => {
                  setAge(e.target.value);
                }}
                sx={{ minWidth: 160 }}
              >
                {AGES.map((a) => (
                  <MenuItem key={a.value} value={a.value}>
                    {t(a.key)}
                  </MenuItem>
                ))}
              </TextField>
            </Stack>
            <BroadcastTable
              tableId="twitch-waiting-broadcasts"
              rows={data.broadcasts}
              labels={view.data?.labels ?? []}
              showChannel
              emptyText={t('broadcasts.waiting_empty')}
            />
          </SectionCard>
        )}
      </QueryState>
    </>
  );
}

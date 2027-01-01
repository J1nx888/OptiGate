import MenuItem from '@mui/material/MenuItem';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import Typography from '@mui/material/Typography';
import { useState } from 'react';
import { Trans, useTranslation } from 'react-i18next';

import {
  type EventSeverity,
  type EventsResponse,
  type SystemEvent,
  useEventsQuery,
} from '@/api/endpoints/events';
import { AppLink } from '@/components/AppLink';
import { StatusChip, type StatusTone } from '@/components/badges';
import { QueryState } from '@/components/QueryState';
import { Hint, SectionCard } from '@/components/SectionCard';
import { matchesSearch, parseSearch } from '@/components/tableSearch';
import { Timestamp } from '@/components/Timestamp';
import { looseT } from '@/i18n/looseT';
import { translateDiagnostic } from '@/i18n/translateDiagnostic';
import { ListRow, ListRows } from '@/components/rows/ListRow';
import { systemPath } from '@/pages/system/sections';

const TONE: Record<EventSeverity, StatusTone> = {
  error: 'blocked',
  recovery: 'allowed',
  info: 'neutral',
};

/** A problem's end belongs with the problems. */
const KINDS = {
  all: ['error', 'recovery', 'info'],
  problems: ['error', 'recovery'],
  changes: ['info'],
} as const satisfies Record<string, readonly EventSeverity[]>;

type Kind = keyof typeof KINDS;

/** What the box noticed by itself: the newest 200 failures, recoveries and
 *  rare changes, newest first. */
export function EventsTab() {
  const { t } = useTranslation('events');
  const query = useEventsQuery();
  return (
    <SectionCard title={t('title')}>
      <Hint>{t('hint')}</Hint>
      <QueryState query={query}>
        {(data) =>
          data.items.length > 0 ? (
            <EventList data={data} />
          ) : (
            <>
              <Typography>{t('empty')}</Typography>
              <Hint>
                <Trans
                  t={t}
                  i18nKey="empty_hint"
                  components={{ health: <AppLink to={systemPath('health')} /> }}
                />
              </Hint>
            </>
          )
        }
      </QueryState>
    </SectionCard>
  );
}

/** What noticed an event: its name, or the code's own for one without. */
function useSourceName() {
  const { t } = useTranslation('events');
  return (source: string) => looseT(t, `sources.${source}`, source);
}

function EventList({ data }: { data: EventsResponse }) {
  const { t } = useTranslation(['events', 'common']);
  // Often the same words as Health's findings, so worded by the same table.
  const { t: th } = useTranslation('health');
  const messageShown = (event: SystemEvent) => translateDiagnostic(th, event.message);
  const sourceName = useSourceName();
  const [kind, setKind] = useState<Kind>('all');
  const [search, setSearch] = useState('');
  const severities: readonly EventSeverity[] = KINDS[kind];
  const query = parseSearch(search);
  const shown = data.items.filter(
    (event) =>
      severities.includes(event.severity) &&
      matchesSearch(query, [
        event.message,
        messageShown(event),
        event.source,
        sourceName(event.source),
        event.severity,
        t(`severity.${event.severity}`),
      ]),
  );
  return (
    <>
      <Stack direction="row" useFlexGap sx={{ flexWrap: 'wrap', gap: 1.5 }}>
        <TextField
          select
          size="small"
          label={t('which')}
          value={kind}
          onChange={(e) => {
            setKind(e.target.value as Kind);
          }}
          sx={{ minWidth: 140 }}
        >
          {(Object.keys(KINDS) as Kind[]).map((name) => (
            <MenuItem key={name} value={name}>
              {t(`kinds.${name}`)}
            </MenuItem>
          ))}
        </TextField>
        <TextField
          type="search"
          size="small"
          value={search}
          onChange={(e) => {
            setSearch(e.target.value);
          }}
          placeholder={t('search')}
          helperText={t('common:status.search_tips')}
          slotProps={{ htmlInput: { 'aria-label': t('search') } }}
          sx={{ flexGrow: 1, maxWidth: 480 }}
        />
      </Stack>
      {shown.length > 0 ? (
        <ListRows label={t('title')}>
          {shown.map((event) => (
            <EventRow
              key={event.id}
              event={event}
              source={sourceName(event.source)}
              text={messageShown(event)}
            />
          ))}
        </ListRows>
      ) : (
        <Typography role="status">{t('none_like_that')}</Typography>
      )}
      {data.items.length >= data.limit && <Hint>{t('limit', { count: data.limit })}</Hint>}
    </>
  );
}

function EventRow({ event, source, text }: { event: SystemEvent; source: string; text: string }) {
  const { t } = useTranslation('events');
  return (
    <ListRow
      hint={
        <>
          <Timestamp value={event.ts} seconds /> · {source}
        </>
      }
      actions={<StatusChip tone={TONE[event.severity]} label={t(`severity.${event.severity}`)} />}
    >
      {text}
    </ListRow>
  );
}

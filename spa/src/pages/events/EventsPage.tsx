import TextField from '@mui/material/TextField';
import { useState } from 'react';
import { Trans, useTranslation } from 'react-i18next';

import { type EventSeverity, type SystemEvent, useEventsQuery } from '@/api/endpoints/events';
import { AppLink } from '@/components/AppLink';
import { StatusChip, type StatusTone } from '@/components/badges';
import { type Column, DataTable } from '@/components/DataTable';
import { QueryState } from '@/components/QueryState';
import { Hint, SectionCard } from '@/components/SectionCard';
import { Timestamp } from '@/components/Timestamp';
import { translateDiagnostic } from '@/i18n/translateDiagnostic';

const TONE: Record<EventSeverity, StatusTone> = {
  error: 'blocked',
  info: 'pending',
  recovery: 'allowed',
};

/** System events (legacy /events): the newest 200 operational failures,
 *  recoveries and rare info events, newest first (the internal planning notes). */
export function EventsPage() {
  const { t } = useTranslation('events');
  // Event messages are often the Health page's warnings/findings: same
  // lookup-table localisation (the internal planning notes §5d).
  const { t: th } = useTranslation('health');
  const { t: tc } = useTranslation('common');
  const query = useEventsQuery();
  const [filter, setFilter] = useState('');

  const columns: Column<SystemEvent>[] = [
    {
      id: 'ts',
      header: t('columns.when'),
      cell: (e) => <Timestamp value={e.ts} seconds />,
      sortKind: 'date',
      sortValue: (e) => e.ts,
      filterValue: (e) => e.ts,
      nowrap: true,
    },
    {
      id: 'source',
      header: t('columns.source'),
      cell: (e) => <code>{e.source}</code>,
      sortKind: 'text',
      sortValue: (e) => e.source,
      filterValue: (e) => e.source,
    },
    {
      id: 'severity',
      header: t('columns.severity'),
      cell: (e) => <StatusChip tone={TONE[e.severity]} label={t(`severity.${e.severity}`)} />,
      sortKind: 'text',
      sortValue: (e) => e.severity,
      filterValue: (e) => e.severity,
    },
    {
      id: 'message',
      header: t('columns.message'),
      cell: (e) => translateDiagnostic(th, e.message),
      sortKind: 'text',
      sortValue: (e) => e.message,
      filterValue: (e) => e.message,
    },
  ];

  return (
    <SectionCard title={t('title')}>
      <Hint>
        <Trans t={t} i18nKey="hint" components={{ code: <code /> }} />
      </Hint>
      <QueryState query={query}>
        {(data) => (
          <>
            {data.items.length > 0 && (
              <TextField
                type="search"
                value={filter}
                onChange={(e) => {
                  setFilter(e.target.value);
                }}
                placeholder={t('search')}
                helperText={tc('status.search_tips')}
                slotProps={{ htmlInput: { 'aria-label': t('search') } }}
                sx={{ maxWidth: 480 }}
              />
            )}
            <DataTable
              tableId="eventsTable"
              ariaLabel={t('title')}
              columns={columns}
              rows={data.items}
              getRowId={(e) => e.id}
              filterText={filter}
              emptyText={t('empty')}
            />
            {data.items.length === 0 && (
              <Hint>
                <Trans
                  t={t}
                  i18nKey="empty_hint"
                  components={{ health: <AppLink to="/health" /> }}
                />
              </Hint>
            )}
            {data.items.length >= data.limit && <Hint>{t('limit', { count: data.limit })}</Hint>}
          </>
        )}
      </QueryState>
    </SectionCard>
  );
}

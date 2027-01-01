import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';

import {
  type ActivityRow,
  type ReportParams,
  type ReportRow,
  useReportTimesQuery,
} from '@/api/endpoints/report';
import { AppLink } from '@/components/AppLink';
import { StatusChip } from '@/components/badges';
import { CheckNameDialog, type CheckNameStart } from '@/components/CheckName';
import { ItemLink } from '@/components/ItemLink';
import { QueryState } from '@/components/QueryState';
import { Hint, SectionCard } from '@/components/SectionCard';
import { formatRecent } from '@/datetime/format';
import { useHouseholdZone } from '@/datetime/useHouseholdZone';
import { formatNumber } from '@/i18n/formatNumber';
import { ListRow, ListRows } from '@/components/rows/ListRow';

import { AllowButton, type Answers } from './SiteAnswer';
import { whoOf } from './who';
import { whyStart } from './whyStart';

/** How many rows are added at a time, so a phone doesn't scroll past them all. */
const ROWS_AT_A_TIME = 25;

/** The log, one row per site and person, the newest first. */
export function WhatHappened({
  rows,
  total,
  params,
  answers,
}: {
  rows: ActivityRow[];
  total: number;
  params: ReportParams;
  answers: Answers;
}) {
  const { t } = useTranslation('report');
  const [why, setWhy] = useState<CheckNameStart | null>(null);
  const [shown, setShown] = useState(ROWS_AT_A_TIME);
  return (
    <SectionCard title={t('happened.title')}>
      {rows.length === 0 ? (
        <Hint>{t('nothing')}</Hint>
      ) : (
        <>
          <Hint>
            {t('happened.hint')}
            {total > rows.length && (
              <>
                {' '}
                {t('happened.capped', {
                  shown: formatNumber(rows.length),
                  total: formatNumber(total),
                })}
              </>
            )}
          </Hint>
          <ListRows label={t('happened.title')}>
            {rows.slice(0, shown).map((row) => (
              <SiteRow key={row.key} row={row} params={params} answers={answers} onWhy={setWhy} />
            ))}
          </ListRows>
          {rows.length > shown && (
            <Button
              sx={{ alignSelf: 'center' }}
              onClick={() => {
                setShown(shown + ROWS_AT_A_TIME);
              }}
            >
              {t('happened.show_more')}
            </Button>
          )}
        </>
      )}
      <CheckNameDialog
        start={why}
        onClose={() => {
          setWhy(null);
        }}
      />
    </SectionCard>
  );
}

function SiteRow({
  row,
  params,
  answers,
  onWhy,
}: {
  row: ActivityRow;
  params: ReportParams;
  answers: Answers;
  onWhy: (start: CheckNameStart) => void;
}) {
  const { t } = useTranslation('report');
  const zone = useHouseholdZone();
  const timesId = useId();
  const [open, setOpen] = useState(false);
  const start = whyStart(row);
  const what = row.series_name ?? row.series_id ?? row.domain;
  const when = formatRecent(row.ts, zone);

  return (
    <ListRow
      hint={
        <>
          <Who row={row} />
          {'. '}
          {row.times === 1
            ? t('happened.once', { when })
            : t('happened.times', { times: formatNumber(row.times), when })}{' '}
          <Because row={row} />
        </>
      }
      actions={
        <>
          <StatusChip
            tone={row.allowed ? 'allowed' : 'blocked'}
            label={row.allowed ? t('happened.allowed') : t('happened.blocked')}
          />
          <AllowButton row={row} what={what} answers={answers} />
          {start && (
            <Button
              size="small"
              aria-label={t('happened.action_for', { action: t('allow.why'), what })}
              onClick={() => {
                onWhy(start);
              }}
            >
              {t('allow.why')}
            </Button>
          )}
          {row.times > 1 && (
            <Button
              size="small"
              aria-label={t('happened.action_for', { action: t('happened.each_time'), what })}
              aria-expanded={open}
              aria-controls={timesId}
              onClick={() => {
                setOpen(!open);
              }}
            >
              {t('happened.each_time')}
            </Button>
          )}
        </>
      }
      below={
        open && (
          <div id={timesId}>
            <EachTime row={row} params={params} what={what} />
          </div>
        )
      }
    >
      <What row={row} />
    </ListRow>
  );
}

/** The show or video, opened on its own service, or the site; with its page
 *  when the row is about that page. */
function What({ row }: { row: ActivityRow }) {
  const { t } = useTranslation('report');
  if (row.series_id) {
    const name = row.series_name ?? row.series_id;
    return (
      <>
        {row.item ? (
          <ItemLink integration={row.item.integration} kind={row.item.kind} id={row.series_id}>
            {name}
          </ItemLink>
        ) : (
          name
        )}
        {t('happened.on', { where: row.item?.name ?? row.domain })}
      </>
    );
  }
  const aboutItsPage = row.times === 1 || row.reason === 'path_not_allowed';
  return (
    <>
      {row.domain}
      {aboutItsPage && row.path}
    </>
  );
}

function Who({ row }: { row: ActivityRow }) {
  const { t } = useTranslation('report');
  return (
    <>
      {row.person}
      {row.person && row.device_id !== null && ', '}
      <Device row={row} />
      {row.devices > 1 && t('happened.more_devices', { count: row.devices - 1 })}
    </>
  );
}

/** The device by name, or the address no device is known by. */
function Device({ row }: { row: ReportRow }) {
  const { t } = useTranslation('report');
  if (row.device_id !== null) {
    return (
      <AppLink to={`/devices/${String(row.device_id)}`}>
        {row.device_label ?? row.device_mac ?? `#${String(row.device_id)}`}
      </AppLink>
    );
  }
  if (row.person) return null;
  if (!row.ip_address) return <>{whoOf(row)}</>;
  return (
    <>
      {row.ip_address} (<AppLink to="/devices">{t('happened.unknown_device')}</AppLink>)
    </>
  );
}

/** Why it was allowed or blocked, and why it can't be allowed here. */
function Because({ row }: { row: ReportRow }) {
  const { t } = useTranslation('report');
  if (!row.reason) return null;
  const { reason, blocked_by: source } = row;
  if (source) return <>{t(`blocked_by.${source.kind}`, { name: source.name })}</>;
  return (
    <>
      {t(`reasons.${reason}`, { defaultValue: reason })}
      {!row.allowed && !row.approvable && <> {t(`unapprovable.${reason}`, { defaultValue: '' })}</>}
    </>
  );
}

/** Each of the times a row stands for: when, on which device, which page. */
function EachTime({ row, params, what }: { row: ActivityRow; params: ReportParams; what: string }) {
  const { t } = useTranslation('report');
  const zone = useHouseholdZone();
  const query = useReportTimesQuery(params, row.id);
  return (
    <QueryState query={query}>
      {({ items, total }) => (
        <>
          {total > items.length && (
            <Hint>
              {t('happened.each_time_capped', {
                shown: formatNumber(items.length),
                total: formatNumber(total),
              })}
            </Hint>
          )}
          <Box
            component="ul"
            aria-label={t('happened.each_time_of', { what })}
            sx={{ m: 0, pl: 3, typography: 'body2', maxHeight: 320, overflowY: 'auto' }}
            tabIndex={0}
          >
            {items.map((item) => (
              <Box component="li" key={item.id} sx={{ overflowWrap: 'anywhere' }}>
                {formatRecent(item.ts, zone)}
                {item.device_id !== null && (
                  <>
                    {' · '}
                    <Device row={item} />
                  </>
                )}
                {item.path && ` · ${item.path}`}
              </Box>
            ))}
          </Box>
        </>
      )}
    </QueryState>
  );
}

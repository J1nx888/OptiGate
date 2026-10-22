import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import type { TFunction } from 'i18next';
import { useTranslation } from 'react-i18next';

import { type ApproveInput, reportApi, type ReportRow } from '@/api/endpoints/report';
import { AppLink } from '@/components/AppLink';
import { StatusChip } from '@/components/badges';
import { type Column, DataTable } from '@/components/DataTable';
import { ItemLink } from '@/components/ItemLink';
import { Hint, SectionCard } from '@/components/SectionCard';
import { splitTimestamp, zoneAbbreviation } from '@/datetime/format';
import { useHouseholdZone } from '@/datetime/useHouseholdZone';
import { useActionMutation } from '@/hooks/useActionMutation';

import { REPORT_INVALIDATE } from './useApprove';

interface ApproveProps {
  approve: (input: ApproveInput) => void;
  busy: boolean;
}

const SMALL = { fontSize: '0.8em' } as const;

/** Legacy .cell-truncate: one line, ellipsis, the full text as a tooltip. */
function Truncate({
  text,
  code = false,
  max = 260,
}: {
  text: string;
  code?: boolean;
  max?: number;
}) {
  return (
    <Box
      component={code ? 'code' : 'span'}
      title={text}
      sx={{
        display: 'inline-block',
        maxWidth: max,
        overflow: 'hidden',
        textOverflow: 'ellipsis',
        whiteSpace: 'nowrap',
        verticalAlign: 'bottom',
      }}
    >
      {text}
    </Box>
  );
}

function TwoLineTime({ iso, zone }: { iso: string | null; zone: string }) {
  if (!iso) return null;
  const { date, time } = splitTimestamp(iso, zone);
  return (
    <time dateTime={iso}>
      {date}
      <br />
      <Typography
        component="span"
        variant="body2"
        color="text.secondary"
        sx={{ fontSize: '0.85em' }}
      >
        {time}
      </Typography>
    </time>
  );
}

/** The Show / Path cell: the show's name with its id under it, else the path. */
function ShowOrPath({ row }: { row: ReportRow }) {
  if (row.series_id) {
    const name = row.series_name ?? row.series_id;
    return (
      <>
        {row.item ? (
          <ItemLink integration={row.item.integration} kind={row.item.kind} id={row.series_id}>
            <Truncate text={name} />
          </ItemLink>
        ) : (
          <Truncate text={name} />
        )}
        {row.series_name && (
          <>
            <br />
            <Typography component="code" color="text.secondary" sx={SMALL}>
              {row.series_id}
            </Typography>
          </>
        )}
      </>
    );
  }
  return row.path ? <Truncate text={row.path} /> : null;
}

function sortStamp(iso: string | null) {
  return iso ?? '';
}

/** Rows someone tapped "Request approval" on; independent of the filter. */
export function PendingRequestsCard({ rows, approve, busy }: { rows: ReportRow[] } & ApproveProps) {
  const { t } = useTranslation('report');
  const zone = useHouseholdZone();
  const dismiss = useActionMutation({
    mutationFn: reportApi.dismiss,
    invalidate: REPORT_INVALIDATE,
  });
  const columns: Column<ReportRow>[] = [
    {
      id: 'requested',
      header: t('pending.requested', { zone: zoneAbbreviation(zone) }),
      cell: (r) => <TwoLineTime iso={r.approval_requested_at} zone={zone} />,
      sortKind: 'date',
      sortValue: (r) => sortStamp(r.approval_requested_at),
      nowrap: true,
    },
    {
      id: 'kid',
      header: t('pending.kid'),
      cell: (r) => r.username,
      sortKind: 'text',
      sortValue: (r) => r.username,
    },
    {
      id: 'domain',
      header: t('columns.domain'),
      cell: (r) => (
        <>
          <code>{r.domain}</code>
          {r.asked_from_kids && <Hint>{t('pending.asked_from_kids')}</Hint>}
        </>
      ),
      sortKind: 'text',
      sortValue: (r) => r.domain,
    },
    {
      id: 'show',
      header: t('columns.show_path'),
      cell: (r) => <ShowOrPath row={r} />,
      sortKind: 'text',
      sortValue: (r) => r.series_name ?? r.series_id ?? r.path,
    },
    {
      id: 'actions',
      header: '',
      cell: (r) => (
        <Stack direction="row" spacing={1} useFlexGap sx={{ flexWrap: 'wrap' }}>
          {r.reason === 'path_not_allowed' ? (
            <Button
              size="small"
              variant="contained"
              disabled={busy}
              onClick={() => {
                approve({ log_id: r.id, scope: 'user' });
              }}
            >
              {t('pending.review_path')}
            </Button>
          ) : (
            <>
              <Button
                size="small"
                variant="contained"
                disabled={busy}
                onClick={() => {
                  approve({ log_id: r.id, scope: 'user' });
                }}
              >
                {t('pending.approve')}
              </Button>
              <Button
                size="small"
                variant="outlined"
                disabled={busy}
                onClick={() => {
                  approve({ log_id: r.id, scope: 'global' });
                }}
              >
                {t('pending.approve_everyone')}
              </Button>
            </>
          )}
          <Button
            size="small"
            disabled={dismiss.isPending}
            onClick={() => {
              dismiss.mutate(r.id);
            }}
          >
            {t('pending.dismiss')}
          </Button>
        </Stack>
      ),
    },
  ];
  return (
    <SectionCard title={t('pending.title', { count: rows.length })} highlight>
      <Hint sx={{ mb: 1 }}>{t('pending.hint')}</Hint>
      <DataTable
        tableId="pendingApprovalsTable"
        ariaLabel={t('pending.aria')}
        columns={columns}
        rows={rows}
        getRowId={(r) => r.id}
        emptyText=""
      />
    </SectionCard>
  );
}

function DeviceCell({ row }: { row: ReportRow }) {
  const { t } = useTranslation('report');
  if (row.device_id !== null) {
    return (
      <>
        <AppLink to={`/devices/${String(row.device_id)}`}>
          {row.device_label ?? row.device_mac ?? `#${String(row.device_id)}`}
        </AppLink>
        {row.device_mac && (
          <>
            <br />
            <Typography component="code" color="text.secondary" sx={SMALL}>
              {row.device_mac}
            </Typography>
          </>
        )}
      </>
    );
  }
  if (row.ip_address) {
    return (
      <>
        <code>{row.ip_address}</code>
        <br />
        <AppLink to="/devices" sx={SMALL}>
          {t('activity.unknown_device')}
        </AppLink>
      </>
    );
  }
  return <>—</>;
}

function ResultCell({ row }: { row: ReportRow }) {
  const { t } = useTranslation('report');
  return (
    <>
      <StatusChip
        tone={row.allowed ? 'allowed' : 'blocked'}
        label={row.allowed ? t('activity.allowed') : t('activity.blocked')}
      />
      {row.reason && (
        <>
          <br />
          <Typography
            component="span"
            variant="body2"
            color="text.secondary"
            sx={SMALL}
            title={row.outcome ? detail(row, t) : undefined}
          >
            {row.outcome ? outcomeText(row, t) : detail(row, t)}
          </Typography>
        </>
      )}
    </>
  );
}

/** The short message: who decided it. */
function outcomeText(row: ReportRow, t: TFunction<'report'>): string {
  const outcome = row.outcome ?? '';
  if (outcome === 'blocked_category' && row.outcome_name) {
    return t('outcomes.blocked_category_named', { name: row.outcome_name });
  }
  return t(`outcomes.${outcome}`, { defaultValue: outcome });
}

/** How it was decided: the reason, and the AdGuard list when one is known. */
function detail(row: ReportRow, t: TFunction<'report'>): string {
  const reason = row.reason ?? '';
  const text = t(`reasons.${reason}`, { defaultValue: reason });
  if (row.outcome === 'blocked_adguard' && row.outcome_name) {
    return t('outcomes.detail_with_list', { detail: text, name: row.outcome_name });
  }
  return text;
}

function ActionCell({ row, approve, busy }: { row: ReportRow } & ApproveProps) {
  const { t } = useTranslation('report');
  if (row.allowed) return null;
  if (!row.approvable) {
    const reason = row.reason ?? '';
    return (
      <Typography
        component="span"
        variant="body2"
        color="text.secondary"
        title={t(`unapprovable.${reason}`, { defaultValue: reason })}
      >
        {t('activity.not_approvable')}
      </Typography>
    );
  }
  // A device-only row (no user at all) is approved for that device.
  const scope = row.user_id !== null ? 'user' : row.device_id !== null ? 'device' : null;
  if (!scope) return null;
  return (
    <Button
      size="small"
      variant="contained"
      disabled={busy}
      onClick={() => {
        approve({ log_id: row.id, scope });
      }}
    >
      {t('activity.approve_for', { name: row.username })}
    </Button>
  );
}

export function RecentActivityCard({ rows, approve, busy }: { rows: ReportRow[] } & ApproveProps) {
  const { t } = useTranslation('report');
  const zone = useHouseholdZone();
  const columns: Column<ReportRow>[] = [
    {
      id: 'time',
      header: t('activity.time', { zone: zoneAbbreviation(zone) }),
      cell: (r) => <TwoLineTime iso={r.ts} zone={zone} />,
      sortKind: 'date',
      sortValue: (r) => r.ts,
      nowrap: true,
    },
    {
      id: 'user',
      header: t('activity.user'),
      cell: (r) => r.username,
      sortKind: 'text',
      sortValue: (r) => r.username,
    },
    {
      id: 'device',
      header: t('activity.device'),
      cell: (r) => <DeviceCell row={r} />,
      sortKind: 'text',
      sortValue: (r) => r.device_label ?? r.device_mac ?? r.ip_address,
    },
    {
      id: 'domain',
      header: t('columns.domain'),
      cell: (r) => <Truncate text={r.domain} code max={200} />,
      sortKind: 'text',
      sortValue: (r) => r.domain,
    },
    {
      id: 'show',
      header: t('columns.show_path'),
      cell: (r) => <ShowOrPath row={r} />,
      sortKind: 'text',
      sortValue: (r) => r.series_name ?? r.series_id ?? r.path,
    },
    {
      id: 'result',
      header: t('activity.result'),
      cell: (r) => <ResultCell row={r} />,
      sortKind: 'text',
      sortValue: (r) => (r.allowed ? 'allowed' : 'blocked'),
    },
    {
      id: 'actions',
      header: '',
      cell: (r) => <ActionCell row={r} approve={approve} busy={busy} />,
    },
  ];
  return (
    <SectionCard title={t('activity.title')}>
      <Hint sx={{ mb: 1 }}>{t('activity.hint')}</Hint>
      <DataTable
        tableId="activityTable"
        ariaLabel={t('activity.aria')}
        columns={columns}
        rows={rows}
        getRowId={(r) => r.id}
        emptyText={t('empty')}
      />
    </SectionCard>
  );
}

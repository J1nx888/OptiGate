import Alert from '@mui/material/Alert';
import Button from '@mui/material/Button';
import Card from '@mui/material/Card';
import CardActionArea from '@mui/material/CardActionArea';
import Checkbox from '@mui/material/Checkbox';
import Dialog from '@mui/material/Dialog';
import DialogActions from '@mui/material/DialogActions';
import DialogContent from '@mui/material/DialogContent';
import DialogTitle from '@mui/material/DialogTitle';
import FormControlLabel from '@mui/material/FormControlLabel';
import Grid from '@mui/material/Grid';
import MenuItem from '@mui/material/MenuItem';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import Typography from '@mui/material/Typography';
import { type ReactNode, useState } from 'react';
import { Trans, useTranslation } from 'react-i18next';
import { Link as RouterLink, useSearchParams } from 'react-router';

import { useEntityLookups } from '@/api/endpoints/lookups';
import {
  type ReportFilters,
  type ReportParams,
  type ReportResponse,
  type ReportStatus,
  useReportQuery,
} from '@/api/endpoints/report';
import { EntityPicker, type PickerOption } from '@/components/EntityPicker';
import { QueryState } from '@/components/QueryState';
import { Hint, SectionCard } from '@/components/SectionCard';

import { ActivityChart, TopDomainsChart } from './ReportCharts';
import { PendingRequestsCard, RecentActivityCard } from './ReportTables';
import { TrafficFigures } from './ReportTraffic';
import { useApprove, type WidenOffer } from './useApprove';

const STATUSES: ReportStatus[] = ['', 'blocked', 'allowed'];
const DEFAULT_DAYS = 7;

const PARAM_NAMES = [
  'target',
  'user',
  'status',
  'days',
  'show_routine',
  'show_native_blocks',
] as const;

/** The filter lives in the URL, as the classic GET form's did. */
function useReportParams(): ReportParams {
  const [search] = useSearchParams();
  return Object.fromEntries(PARAM_NAMES.map((name) => [name, search.get(name) ?? ''])) as Record<
    (typeof PARAM_NAMES)[number],
    string
  >;
}

type ParamValues = Partial<Record<(typeof PARAM_NAMES)[number], string>>;

/** Only the set values, like the classic GET form. */
function reportSearch(values: ParamValues) {
  return new URLSearchParams(
    Object.entries(values).filter((entry): entry is [string, string] => Boolean(entry[1])),
  );
}

function reportUrl(values: ParamValues) {
  const query = reportSearch(values).toString();
  return query ? `/report?${query}` : '/report';
}

export function ReportPage() {
  const params = useReportParams();
  const query = useReportQuery(params);
  const { approve, pending, widen, closeWiden } = useApprove();
  return (
    <>
      <QueryState query={query}>
        {(data) => (
          <>
            {data.resolver_error && <ResolverErrorBanner error={data.resolver_error} />}
            {data.pending.length > 0 && (
              <PendingRequestsCard rows={data.pending} approve={approve} busy={pending} />
            )}
            <ReportFilterCard
              key={JSON.stringify(data.filters)}
              filters={data.filters}
              hidden={data.hidden}
            />
            <StatStrip data={data} />
            <Grid container spacing={2}>
              <Grid size={{ xs: 12, md: 6 }}>
                <ActivityChart daily={data.daily} days={data.filters.days} />
              </Grid>
              <Grid size={{ xs: 12, md: 6 }}>
                <TopDomainsChart top={data.top_domains} />
              </Grid>
            </Grid>
            <TrafficFigures traffic={data.traffic} />
            <RecentActivityCard rows={data.rows} approve={approve} busy={pending} />
          </>
        )}
      </QueryState>
      {widen && (
        <WidenDialog
          widen={widen}
          busy={pending}
          onClose={closeWiden}
          onConfirm={() => {
            approve({ ...widen.input, widen_to: widen.offer.parent });
          }}
        />
      )}
    </>
  );
}

function ResolverErrorBanner({ error }: { error: string }) {
  const { t } = useTranslation('report');
  return (
    <Alert severity="error" sx={{ mb: 2 }}>
      <Trans
        t={t}
        i18nKey="resolver_error"
        values={{ error }}
        components={{ code: <code />, file: <code /> }}
      />
    </Alert>
  );
}

function ReportFilterCard({
  filters,
  hidden,
}: {
  filters: ReportFilters;
  hidden: ReportResponse['hidden'];
}) {
  const { t } = useTranslation(['report', 'domains']);
  const [, setSearch] = useSearchParams();
  const lookups = useEntityLookups();
  const [target, setTarget] = useState(filters.target?.target ?? '');
  const [status, setStatus] = useState<ReportStatus>(filters.status);
  const [days, setDays] = useState(filters.days);
  const [routine, setRoutine] = useState(filters.show_routine);
  const [native, setNative] = useState(filters.show_native_blocks);
  const kind = (k: 'user' | 'group' | 'device', label: string) =>
    t('domains:filter.option', { label, kind: t(`domains:filter.kinds.${k}`) });
  const options: PickerOption<string>[] = [
    { id: '', label: t('filter.all') },
    ...(lookups.data?.users ?? []).map((u) => ({
      id: `user:${String(u.id)}`,
      label: kind('user', u.label),
    })),
    ...(lookups.data?.groups ?? []).map((g) => ({
      id: `group:${String(g.id)}`,
      label: kind('group', g.label),
    })),
    ...(lookups.data?.devices ?? []).map((d) => ({
      id: `device:${String(d.id)}`,
      label: kind('device', d.label),
    })),
  ];
  // Until the lookups load, keep the server's label for the current target.
  if (filters.target && !options.some((o) => o.id === filters.target?.target)) {
    options.push({ id: filters.target.target, label: filters.target.label });
  }
  return (
    <SectionCard title={t('filter.title')}>
      <Stack
        component="form"
        aria-label={t('filter.title')}
        direction={{ xs: 'column', md: 'row' }}
        spacing={1}
        useFlexGap
        sx={{ alignItems: { md: 'center' }, flexWrap: 'wrap', mb: 1 }}
        onSubmit={(e) => {
          e.preventDefault();
          // All at once, like the classic GET form; the legacy ?user= goes.
          setSearch(
            reportSearch({
              target,
              status,
              days: days === DEFAULT_DAYS ? '' : String(days),
              show_routine: routine ? '1' : '',
              show_native_blocks: native ? '1' : '',
            }),
          );
        }}
      >
        <div style={{ minWidth: 260, flex: 1, maxWidth: 360 }}>
          <EntityPicker
            label={t('filter.who')}
            placeholder={t('filter.all')}
            options={options}
            loading={lookups.isPending}
            value={target}
            onChange={(next) => {
              setTarget(next ?? '');
            }}
          />
        </div>
        <TextField
          select
          label={t('filter.status')}
          value={status}
          onChange={(e) => {
            setStatus(e.target.value as ReportStatus);
          }}
          sx={{ minWidth: 160 }}
        >
          {STATUSES.map((value) => (
            <MenuItem key={value} value={value}>
              {value === 'blocked'
                ? t('filter.status_blocked')
                : value === 'allowed'
                  ? t('filter.status_allowed')
                  : t('filter.status_all')}
            </MenuItem>
          ))}
        </TextField>
        <TextField
          select
          label={t('filter.days')}
          value={days}
          onChange={(e) => {
            setDays(Number(e.target.value));
          }}
          sx={{ minWidth: 160 }}
        >
          {filters.day_options.map((d) => (
            <MenuItem key={d} value={d}>
              {t('filter.last_days', { count: d })}
            </MenuItem>
          ))}
        </TextField>
        <FormControlLabel
          control={
            <Checkbox
              checked={routine}
              onChange={(e) => {
                setRoutine(e.target.checked);
              }}
            />
          }
          label={t('filter.show_routine')}
        />
        <FormControlLabel
          control={
            <Checkbox
              checked={native}
              onChange={(e) => {
                setNative(e.target.checked);
              }}
            />
          }
          label={t('filter.show_native_blocks')}
        />
        <Stack direction="row" spacing={1}>
          <Button type="submit" variant="contained">
            {t('filter.apply')}
          </Button>
          {!filters.is_default && (
            <Button component={RouterLink} to="/report">
              {t('filter.clear')}
            </Button>
          )}
        </Stack>
      </Stack>
      <Hint>
        {hidden.routine > 0 && <>{t('filter.hidden_routine', { count: hidden.routine })} </>}
        {hidden.native_blocks > 0 && (
          <>{t('filter.hidden_native', { count: hidden.native_blocks })} </>
        )}
        {t('filter.hint')}
      </Hint>
    </SectionCard>
  );
}

function StatTile({
  value,
  label,
  to,
  active,
}: {
  value: ReactNode;
  label: string;
  to?: string;
  active?: boolean;
}) {
  const content = (
    <Stack sx={{ p: 2, alignItems: 'center' }}>
      <Typography variant="h4" component="span">
        {value}
      </Typography>
      <Typography variant="body2" color="text.secondary">
        {label}
      </Typography>
    </Stack>
  );
  return (
    <Card
      variant="outlined"
      sx={{
        flex: 1,
        minWidth: 120,
        ...(active && { borderColor: 'primary.main', borderWidth: 2 }),
      }}
    >
      {to ? (
        <CardActionArea component={RouterLink} to={to} aria-current={active ? 'true' : undefined}>
          {content}
        </CardActionArea>
      ) : (
        content
      )}
    </Card>
  );
}

/** Totals; Allowed and Blocked filter to just that (keeping who and days,
 *  like the classic links). */
function StatStrip({ data }: { data: ReportResponse }) {
  const { t } = useTranslation('report');
  const { totals, filters } = data;
  const keep = {
    target: filters.target?.target ?? '',
    days: filters.days === DEFAULT_DAYS ? '' : String(filters.days),
  };
  return (
    <Stack direction="row" spacing={2} useFlexGap sx={{ flexWrap: 'wrap', mb: 2 }}>
      <StatTile value={totals.total} label={t('stats.shown')} />
      <StatTile
        value={totals.allowed}
        label={t('stats.allowed')}
        to={reportUrl({ ...keep, status: 'allowed' })}
        active={filters.status === 'allowed'}
      />
      <StatTile
        value={totals.blocked}
        label={t('stats.blocked')}
        to={reportUrl({ ...keep, status: 'blocked' })}
        active={filters.status === 'blocked'}
      />
      <StatTile
        value={totals.total ? t('stats.pct', { pct: totals.blocked_pct }) : '--'}
        label={t('stats.blocked_pct')}
      />
    </Stack>
  );
}

/** The classic "Allow all of <parent>?" page, as a dialog (D18-2). */
function WidenDialog({
  widen,
  busy,
  onClose,
  onConfirm,
}: {
  widen: WidenOffer;
  busy: boolean;
  onClose: () => void;
  onConfirm: () => void;
}) {
  const { t } = useTranslation('report');
  const { offer } = widen;
  const label =
    offer.label_kind === 'everyone'
      ? t('widen.everyone')
      : offer.label_kind === 'group'
        ? t('widen.this_group')
        : offer.label;
  return (
    <Dialog open onClose={onClose} aria-labelledby="widen-title">
      <DialogTitle id="widen-title">{t('widen.title', { host: offer.host })}</DialogTitle>
      <DialogContent>
        <Typography>
          <Trans
            t={t}
            i18nKey={offer.categories.length ? 'widen.body_categories' : 'widen.body'}
            values={{
              host: offer.host,
              parent: offer.parent,
              categories: offer.categories.join(', '),
              label,
            }}
            components={{ strong: <strong /> }}
          />
        </Typography>
      </DialogContent>
      <DialogActions sx={{ flexWrap: 'wrap', gap: 1 }}>
        <Button onClick={onClose}>{t('widen.cancel')}</Button>
        <Button variant="contained" disabled={busy} onClick={onConfirm}>
          {t('widen.confirm', { parent: offer.parent, label })}
        </Button>
      </DialogActions>
    </Dialog>
  );
}

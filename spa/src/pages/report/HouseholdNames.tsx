import Button from '@mui/material/Button';
import Grid from '@mui/material/Grid';
import Typography from '@mui/material/Typography';
import { useTranslation } from 'react-i18next';

import { type DnsHousehold, type DnsName, reportApi, reportKeys } from '@/api/endpoints/report';
import { type Column, DataTable } from '@/components/DataTable';
import { Hint } from '@/components/SectionCard';
import { formatTimestamp } from '@/datetime/format';
import { useHouseholdZone } from '@/datetime/useHouseholdZone';
import { useActionMutation } from '@/hooks/useActionMutation';
import { formatNumber } from '@/i18n/formatNumber';

/** What only the DNS server knows, for the whole household: the names looked
 *  up and stopped most, and its saved answers (internal #500). */
export function HouseholdNames({ household }: { household: DnsHousehold }) {
  const { t } = useTranslation('report');
  const zone = useHouseholdZone();
  const clear = useActionMutation({
    mutationFn: reportApi.clearDnsCache,
    invalidate: [reportKeys.dnsActivityAll],
  });
  if (!household.available) {
    return (
      <Hint>
        {household.reason === 'too_old'
          ? t('lookups.household.too_old', { days: household.days })
          : t(`lookups.household.${household.reason}`)}
      </Hint>
    );
  }
  return (
    <>
      <Hint>
        {t('lookups.household.hint')}{' '}
        {household.partial &&
          t('lookups.household.partial', {
            days: household.days,
            from: formatTimestamp(household.from, zone),
          })}
      </Hint>
      <Grid container spacing={2}>
        <Grid size={{ xs: 12, md: 6 }}>
          <NamesTable
            id="reportDnsTopNames"
            title={t('lookups.household.top_domains')}
            rows={household.top_domains}
          />
        </Grid>
        <Grid size={{ xs: 12, md: 6 }}>
          <NamesTable
            id="reportDnsTopBlocked"
            title={t('lookups.household.top_blocked')}
            rows={household.top_blocked}
          />
        </Grid>
      </Grid>
      <Typography>
        {t('lookups.household.cache', {
          count: household.cached_entries,
          formatted: formatNumber(household.cached_entries),
        })}
      </Typography>
      <Hint>{t('lookups.household.clear_hint')}</Hint>
      <Button
        variant="outlined"
        sx={{ alignSelf: 'start' }}
        disabled={clear.isPending}
        onClick={() => {
          clear.mutate(undefined);
        }}
      >
        {t('lookups.household.clear')}
      </Button>
    </>
  );
}

function NamesTable({ id, title, rows }: { id: string; title: string; rows: DnsName[] }) {
  const { t } = useTranslation('report');
  const columns: Column<DnsName>[] = [
    {
      id: 'name',
      header: t('lookups.columns.name'),
      cell: (row) => row.name,
      sortKind: 'text',
      sortValue: (row) => row.name,
    },
    {
      id: 'count',
      header: t('lookups.columns.lookups'),
      cell: (row) => formatNumber(row.count),
      sortKind: 'num',
      sortValue: (row) => row.count,
      align: 'right',
    },
  ];
  return (
    <>
      <Typography component="h3" variant="subtitle2">
        {title}
      </Typography>
      <DataTable
        tableId={id}
        ariaLabel={title}
        columns={columns}
        rows={rows}
        getRowId={(row) => row.name}
        emptyText={t('lookups.none')}
      />
    </>
  );
}

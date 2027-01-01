import Link from '@mui/material/Link';
import MenuItem from '@mui/material/MenuItem';
import Stack from '@mui/material/Stack';
import Switch from '@mui/material/Switch';
import Table from '@mui/material/Table';
import TableBody from '@mui/material/TableBody';
import TableCell from '@mui/material/TableCell';
import TableHead from '@mui/material/TableHead';
import TableRow from '@mui/material/TableRow';
import TextField from '@mui/material/TextField';
import Typography from '@mui/material/Typography';
import { type TFunction } from 'i18next';
import { useId, useState } from 'react';
import { Trans, useTranslation } from 'react-i18next';
import { Link as RouterLink } from 'react-router';

import {
  type BlockedService,
  blockedServicesApi,
  type BlockedServicesResponse,
  type CoveringCategory,
  SERVICE_GROUPS,
  type ServiceCategory,
  type ServiceInfo,
  useBlockedServicesQuery,
} from '@/api/endpoints/blockedServices';
import { AppLink } from '@/components/AppLink';
import { StatusChip } from '@/components/badges';
import { BusyButton } from '@/components/BusyButton';
import { type Column, DataTable } from '@/components/DataTable';
import { QueryState } from '@/components/QueryState';
import { Hint } from '@/components/SectionCard';
import { Timestamp } from '@/components/Timestamp';
import { useActionMutation } from '@/hooks/useActionMutation';
import { looseT } from '@/i18n/looseT';
import { RuleFold } from '@/pages/rules/RuleFold';

import { CATEGORY_INVALIDATE } from './shared';

/** The service list's own page (its licence and history). */
const LIST_PAGE = 'https://github.com/AdguardTeam/HostlistsRegistry';

/** The group filter's value for every group. */
const ALL_GROUPS = '';

/** Categories tab: popular apps and sites blocked with one switch each (docs/features/blocked-services.md). A
 *  turned-on service is a category in the list above; its own page narrows who it blocks and when. */
export function ServicesCard() {
  const { t } = useTranslation('categories');
  const services = useBlockedServicesQuery();
  return (
    <RuleFold
      section="services"
      title={t('services.title')}
      summary={
        services.data &&
        t('services.summary', {
          on: services.data.items.filter((item) => item.category?.enabled).length,
          total: services.data.items.length,
        })
      }
    >
      <Hint>
        <Trans
          t={t}
          i18nKey="services.hint"
          components={{
            a: <Link href={LIST_PAGE} target="_blank" rel="noopener noreferrer" />,
          }}
        />
      </Hint>
      <QueryState query={services}>{(data) => <ServicesBody data={data} />}</QueryState>
    </RuleFold>
  );
}

function ServicesBody({ data }: { data: BlockedServicesResponse }) {
  const { t } = useTranslation(['categories', 'common']);
  const [group, setGroup] = useState(ALL_GROUPS);
  const [nameFilter, setNameFilter] = useState('');
  const [shown, setShown] = useState<string | null>(null);
  const skipsId = useId();
  const toggle = useActionMutation({
    mutationFn: blockedServicesApi.setEnabled,
    invalidate: CATEGORY_INVALIDATE,
  });
  const update = useActionMutation({
    mutationFn: blockedServicesApi.updateNow,
    invalidate: CATEGORY_INVALIDATE,
  });
  const groupName = (id: string | null) =>
    id === null ? '' : looseT(t, `services.groups.${id}`, id);
  const groups = [
    ...SERVICE_GROUPS.filter((g) => data.items.some((item) => item.group === g)),
    ...new Set(
      data.items
        .map((item) => item.group)
        .filter(
          (g): g is string => g !== null && !(SERVICE_GROUPS as readonly string[]).includes(g),
        ),
    ),
  ];
  const rows =
    group === ALL_GROUPS ? data.items : data.items.filter((item) => item.group === group);

  const columns: Column<BlockedService>[] = [
    {
      id: 'name',
      header: t('services.columns.name'),
      cell: (item) => (
        <Stack
          direction="row"
          spacing={1}
          useFlexGap
          sx={{ alignItems: 'center', flexWrap: 'wrap' }}
        >
          <span>{item.name}</span>
          {!item.listed && (
            <StatusChip
              tone="neutral"
              label={t('services.not_listed')}
              title={t('services.not_listed_title')}
            />
          )}
          {item.skipped.length > 0 && (
            <Link
              component="button"
              type="button"
              variant="body2"
              aria-expanded={shown === item.id}
              aria-controls={shown === item.id ? skipsId : undefined}
              onClick={() => {
                setShown(shown === item.id ? null : item.id);
              }}
            >
              {t('services.rules_not_used', { count: item.skipped.length })}
            </Link>
          )}
          <AlsoBlockedBy categories={item.also_blocked_by} />
          {item.integration && (
            <Typography variant="caption" color="text.secondary" sx={{ flexBasis: '100%' }}>
              <Trans
                t={t}
                i18nKey="services.watch_page"
                values={{ name: item.integration.name }}
                components={{ a: <AppLink to={`/${item.integration.admin_path}`} /> }}
              />
            </Typography>
          )}
        </Stack>
      ),
      sortKind: 'text',
      sortValue: (item) => item.name,
      filterValue: (item) => item.name,
    },
    {
      id: 'group',
      header: t('services.columns.group'),
      cell: (item) => groupName(item.group),
      sortKind: 'text',
      sortValue: (item) => groupName(item.group),
    },
    {
      id: 'domains',
      header: t('services.columns.domains'),
      cell: (item) => item.entry_count,
      sortKind: 'num',
      sortValue: (item) => item.entry_count,
      align: 'right',
    },
    {
      id: 'blocked_for',
      header: t('services.columns.blocked_for'),
      cell: (item) =>
        item.category ? (
          <Link component={RouterLink} to={`/categories/${String(item.category.id)}`}>
            {blockedFor(t, item.category)}
          </Link>
        ) : (
          t('services.off')
        ),
    },
    {
      id: 'on',
      header: t('services.columns.on'),
      cell: (item) => {
        const checked = item.category?.enabled ?? false;
        return (
          <Switch
            checked={checked}
            // A service the list dropped, or one with no domains, can be turned off, not on.
            disabled={toggle.isPending || (!checked && (!item.listed || item.entry_count === 0))}
            slotProps={{ input: { 'aria-label': t('services.on_for', { name: item.name }) } }}
            onChange={(e) => {
              toggle.mutate({ id: item.id, enabled: e.target.checked });
            }}
          />
        );
      },
    },
  ];

  const shownItem = data.items.find((item) => item.id === shown);

  return (
    <Stack spacing={1}>
      <Hint>
        <CatalogStatus catalog={data.catalog} />
      </Hint>
      {data.items.length > 0 && (
        <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1}>
          <TextField
            select
            size="small"
            label={t('services.group_filter')}
            value={group}
            onChange={(e) => {
              setGroup(e.target.value);
            }}
            // "All groups" is the empty value, which a select hides unless asked to show it.
            slotProps={{ select: { displayEmpty: true }, inputLabel: { shrink: true } }}
            sx={{ minWidth: 200 }}
          >
            <MenuItem value={ALL_GROUPS}>{t('services.all_groups')}</MenuItem>
            {groups.map((g) => (
              <MenuItem key={g} value={g}>
                {groupName(g)}
              </MenuItem>
            ))}
          </TextField>
          <TextField
            type="search"
            size="small"
            value={nameFilter}
            onChange={(e) => {
              setNameFilter(e.target.value);
            }}
            placeholder={t('services.name_filter')}
            slotProps={{ htmlInput: { 'aria-label': t('services.name_filter') } }}
            sx={{ maxWidth: 280 }}
          />
        </Stack>
      )}
      <DataTable
        tableId="servicesTable"
        ariaLabel={t('services.aria')}
        columns={columns}
        rows={rows}
        getRowId={(item) => item.id}
        filterText={nameFilter}
        emptyText={t('services.empty')}
      />
      {shownItem && <SkippedRules id={skipsId} item={shownItem} />}
      <div>
        <BusyButton
          variant="contained"
          busy={update.isPending}
          busyLabel={t('services.updating')}
          onClick={() => {
            update.mutate();
          }}
        >
          {t('services.update')}
        </BusyButton>
      </div>
    </Stack>
  );
}

/** When the list was last downloaded, or why it wasn't. */
function CatalogStatus({ catalog }: { catalog: BlockedServicesResponse['catalog'] }) {
  const { t } = useTranslation('categories');
  if (catalog.error) return <>{t('services.error', { error: catalog.error })}</>;
  if (!catalog.updated_at) return <>{t('services.never')}</>;
  return (
    <Trans
      t={t}
      i18nKey="services.updated"
      components={{ time: <Timestamp value={catalog.updated_at} /> }}
    />
  );
}

/** Who a turned-on service's category blocks: Off, Everyone, or its people, groups and devices, and its
 *  schedules. */
function blockedFor(t: TFunction<'categories'>, category: ServiceCategory): string {
  if (!category.enabled) return t('services.off');
  const { access } = category;
  const parts = access.is_global
    ? [t('services.everyone')]
    : [
        access.user_ids.length && t('services.people', { count: access.user_ids.length }),
        access.group_ids.length && t('services.groups_count', { count: access.group_ids.length }),
        access.device_ids.length && t('services.devices', { count: access.device_ids.length }),
      ].filter((part): part is string => Boolean(part));
  if (category.schedule_count) {
    parts.push(t('services.schedules', { count: category.schedule_count }));
  }
  return parts.length ? parts.join(', ') : t('services.nobody');
}

/** The other categories that block some of a service's domains, each linking to its page: turning the service
 *  off leaves those blocked. */
export function AlsoBlockedBy({ categories }: { categories: CoveringCategory[] }) {
  const { t } = useTranslation('categories');
  if (!categories.length) return null;
  return (
    <Typography variant="caption" color="text.secondary" sx={{ flexBasis: '100%' }}>
      {t('services.also_blocked_by')}{' '}
      {categories.map((category, index) => (
        <span key={category.id}>
          {index > 0 && ', '}
          <Link
            component={RouterLink}
            to={`/categories/${String(category.id)}`}
            title={t('services.also_blocked_by_title', { count: category.count })}
          >
            {category.name}
          </Link>
        </span>
      ))}
    </Typography>
  );
}

/** A service's rules that aren't domains of its category, each with why. */
export function SkippedRules({ id, item }: { id: string; item: ServiceInfo }) {
  const { t } = useTranslation('categories');
  const title = t('services.skipped_title', { name: item.name });
  return (
    <div id={id}>
      <Hint>{title}</Hint>
      <Table size="small" aria-label={title} sx={{ maxWidth: 720 }}>
        <TableHead>
          <TableRow>
            <TableCell>{t('services.skipped_rule')}</TableCell>
            <TableCell>{t('services.skipped_reason')}</TableCell>
          </TableRow>
        </TableHead>
        <TableBody>
          {item.skipped.map((skipped, index) => (
            // A list can repeat a rule, so the row's place is its key.
            <TableRow key={index}>
              <TableCell>
                <code>{skipped.rule}</code>
              </TableCell>
              <TableCell>{t(`services.skip_reasons.${skipped.reason}`)}</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}

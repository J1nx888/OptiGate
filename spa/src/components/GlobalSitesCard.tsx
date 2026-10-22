import { Trans, useTranslation } from 'react-i18next';

import type { AssignedDomain } from '@/api/endpoints/users';

import { AppLink } from './AppLink';
import { ModeChip } from './badges';
import { type Column, DataTable } from './DataTable';
import { PatternText } from './PatternText';
import { Hint, SectionCard } from './SectionCard';

type GlobalDomain = AssignedDomain & { note: string | null };

/** Every global, non-protected domain: what the "N assigned" counts include
 *  on top of a person's or group's own sites (user and group pages). */
export function GlobalSitesCard({ domains }: { domains: GlobalDomain[] }) {
  const { t } = useTranslation();
  const columns: Column<GlobalDomain>[] = [
    {
      id: 'pattern',
      header: t('global_sites.columns.domain'),
      cell: (d) => <PatternText display={d.pattern_display} isRegex={d.is_regex} />,
      sortKind: 'text',
      sortValue: (d) => d.pattern_display,
    },
    {
      id: 'mode',
      header: t('global_sites.columns.mode'),
      cell: (d) => <ModeChip mode={d.mode} />,
      sortKind: 'text',
      sortValue: (d) => d.mode,
    },
    {
      id: 'note',
      header: t('global_sites.columns.note'),
      cell: (d) => d.note ?? '',
      sortKind: 'text',
      sortValue: (d) => d.note,
    },
  ];
  return (
    <SectionCard title={t('global_sites.title', { count: domains.length })}>
      <Hint>{t('global_sites.about')}</Hint>
      <DataTable
        tableId="userGlobalSitesTable"
        ariaLabel={t('global_sites.aria')}
        columns={columns}
        rows={domains}
        getRowId={(d) => d.pattern}
        emptyText={t('global_sites.empty')}
      />
      <Hint>
        <Trans t={t} i18nKey="global_sites.hint" components={{ a: <AppLink to="/domains" /> }} />
      </Hint>
    </SectionCard>
  );
}

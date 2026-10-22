import TablePagination from '@mui/material/TablePagination';
import { keepPreviousData, type QueryKey, useQuery } from '@tanstack/react-query';
import { type ReactNode, useState } from 'react';
import { useTranslation } from 'react-i18next';

import type { AssignedDomain } from '@/api/endpoints/users';
import type { Paginated } from '@/api/types';

import { ModeChip } from './badges';
import { type Column, DataTable } from './DataTable';
import { PatternText } from './PatternText';
import { Hint, SectionCard } from './SectionCard';

interface Props {
  tableId: string;
  title: (count: number) => string;
  ariaLabel: string;
  emptyText: string;
  hint: ReactNode;
  /** One page of the sites (a user's or a group's), and its query key. */
  queryKey: (page: number, perPage: number | undefined) => QueryKey;
  fetchPage: (page: number, perPage: number | undefined) => Promise<Paginated<AssignedDomain>>;
}

/** A person's or group's own assigned sites, paginated. The page state is
 *  the card's own (not the URL): a detail page has one URL for every card
 *  (deliberate change D12-2). */
export function PagedSitesCard(props: Props) {
  const { tableId, title, ariaLabel, emptyText, hint } = props;
  const { t } = useTranslation();
  const [page, setPage] = useState(1);
  const [perPage, setPerPage] = useState<number | undefined>(undefined);
  const query = useQuery({
    queryKey: props.queryKey(page, perPage),
    queryFn: () => props.fetchPage(page, perPage),
    placeholderData: keepPreviousData,
  });
  const info = query.data?.page;
  const columns: Column<AssignedDomain>[] = [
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
  ];
  return (
    <SectionCard title={title(info?.total ?? 0)}>
      <DataTable
        tableId={tableId}
        ariaLabel={ariaLabel}
        columns={columns}
        rows={query.data?.items ?? []}
        getRowId={(d) => d.pattern}
        emptyText={emptyText}
      />
      {/* Like the classic card: no pagination for a list that fits on the
          smallest page. */}
      {info && info.total > Math.min(...info.per_page_options) && (
        <TablePagination
          component="div"
          count={info.total}
          page={info.page - 1}
          rowsPerPage={info.per_page}
          rowsPerPageOptions={info.per_page_options}
          onPageChange={(_e, zeroBased) => {
            setPage(zeroBased + 1);
          }}
          onRowsPerPageChange={(e) => {
            setPerPage(Number(e.target.value));
            setPage(1);
          }}
          labelRowsPerPage={t('pagination.per_page')}
          labelDisplayedRows={({ from, to, count }) => t('pagination.range', { from, to, count })}
        />
      )}
      <Hint>{hint}</Hint>
    </SectionCard>
  );
}

import TablePagination from '@mui/material/TablePagination';
import { useTranslation } from 'react-i18next';

import type { PageInfo } from '@/api/types';

/** What the bar asks for: another page, or another page size (which starts
 *  again at page 1). A list page passes its ListParams.update. */
export type PageChange = { page: number } | { per_page: number };

export function PaginationBar({
  info,
  onChange,
}: {
  info: PageInfo;
  onChange: (change: PageChange) => void;
}) {
  const { t } = useTranslation();
  return (
    <TablePagination
      component="div"
      count={info.total}
      page={info.page - 1}
      rowsPerPage={info.per_page}
      rowsPerPageOptions={info.per_page_options}
      onPageChange={(_e, zeroBased) => {
        onChange({ page: zeroBased + 1 });
      }}
      onRowsPerPageChange={(e) => {
        onChange({ per_page: Number(e.target.value) });
      }}
      labelRowsPerPage={t('pagination.per_page')}
      labelDisplayedRows={({ from, to, count }) => t('pagination.range', { from, to, count })}
    />
  );
}

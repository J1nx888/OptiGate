import TablePagination from '@mui/material/TablePagination';
import { useTranslation } from 'react-i18next';

import type { PageInfo } from '@/api/types';
import type { ListParams } from '@/hooks/useListParams';

export function PaginationBar({ info, params }: { info: PageInfo; params: ListParams }) {
  const { t } = useTranslation();
  return (
    <TablePagination
      component="div"
      count={info.total}
      page={info.page - 1}
      rowsPerPage={info.per_page}
      rowsPerPageOptions={info.per_page_options}
      onPageChange={(_e, zeroBased) => {
        params.update({ page: zeroBased + 1 });
      }}
      onRowsPerPageChange={(e) => {
        params.update({ per_page: Number(e.target.value) });
      }}
      labelRowsPerPage={t('pagination.per_page')}
      labelDisplayedRows={({ from, to, count }) => t('pagination.range', { from, to, count })}
    />
  );
}

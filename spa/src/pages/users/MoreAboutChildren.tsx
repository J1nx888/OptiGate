import { faDownload } from '@fortawesome/free-solid-svg-icons';
import { FontAwesomeIcon } from '@fortawesome/react-fontawesome';
import Button from '@mui/material/Button';
import { useTranslation } from 'react-i18next';

import { DownloadButton } from '@/components/DownloadButton';
import { RememberedAccordion } from '@/components/RememberedAccordion';
import { ListRow, ListRows } from '@/components/rows/ListRow';

/** What a parent seldom needs here: the certificate a new device may need,
 *  and the list as a file. */
export function MoreAboutChildren() {
  const { t } = useTranslation('users');
  return (
    <RememberedAccordion id="children-more" title={t('list.more')} heading="h2">
      <ListRows label={t('list.more')}>
        <ListRow
          hint={t('list.certificate_hint')}
          actions={
            <Button
              size="small"
              href="/ca-cert"
              aria-label={t('list.certificate_aria')}
              startIcon={<FontAwesomeIcon icon={faDownload} />}
            >
              {t('list.download')}
            </Button>
          }
        >
          {t('list.certificate')}
        </ListRow>
        <ListRow
          hint={t('list.spreadsheet_hint')}
          actions={<DownloadButton href="/users/export.csv" label={t('list.download')} />}
        >
          {t('list.spreadsheet')}
        </ListRow>
      </ListRows>
    </RememberedAccordion>
  );
}

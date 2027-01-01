import Chip from '@mui/material/Chip';
import Link from '@mui/material/Link';
import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import { useTranslation } from 'react-i18next';

const PLAY_STORE = 'https://play.google.com/store/apps/details?id=';

/** What names an app; `on_phone` false is one a parent decided that has gone since. */
export interface NamedApp {
  package: string;
  label: string;
  preloaded: boolean;
  on_phone?: boolean;
}

/** An app on a managed phone: its name, linked to its Play Store page so a
 *  parent can judge it (internal #451), its package and where it came from.
 *  The link opens a new tab and never ticks the row it sits in. */
export function AppName({ app }: { app: NamedApp }) {
  const { t } = useTranslation('away');
  return (
    <Stack direction="row" useFlexGap sx={{ columnGap: 1, alignItems: 'center', flexWrap: 'wrap' }}>
      <Link
        href={`${PLAY_STORE}${encodeURIComponent(app.package)}`}
        target="_blank"
        rel="noopener noreferrer"
        title={t('apps.play_store', { app: app.label })}
        onClick={(e) => {
          e.stopPropagation();
        }}
      >
        {app.label}
      </Link>
      <Typography variant="caption" color="text.secondary">
        {app.package}
      </Typography>
      {app.preloaded && <Chip size="small" label={t('apps.preloaded')} />}
      {app.on_phone === false && (
        <Chip size="small" variant="outlined" label={t('apps.not_on_phone')} />
      )}
    </Stack>
  );
}

import Alert from '@mui/material/Alert';
import LinearProgress from '@mui/material/LinearProgress';
import { useTheme } from '@mui/material/styles';
import Typography from '@mui/material/Typography';
import { useTranslation } from 'react-i18next';

import { type YouTubePurpose, useYouTubeUsageQuery } from '@/api/endpoints/youtube';
import { Hint } from '@/components/SectionCard';
import { Timestamp } from '@/components/Timestamp';
import { formatNumber } from '@/i18n/formatNumber';

import { UsageFrame } from '../curated/UsageFrame';
import { useYouTubeText } from './text';

const PURPOSES: YouTubePurpose[] = ['search', 'sync', 'approval', 'resolve'];

/** Google's daily allowance: requests, and searches counted on their own. */
export function UsageCard() {
  const { t } = useTranslation('integrations');
  const text = useYouTubeText();
  const theme = useTheme();
  const query = useYouTubeUsageQuery();
  const colors: Record<YouTubePurpose, string> = {
    search: theme.palette.primary.main,
    sync: theme.palette.success.main,
    approval: theme.palette.warning.main,
    resolve: theme.palette.text.secondary,
  };
  return (
    <UsageFrame
      text={text}
      query={query}
      purposes={PURPOSES}
      label={(p) => t(`youtube.usage.purpose.${p}`)}
      color={(p) => colors[p]}
      head={(u) => (
        <>
          {u.exhausted && <Alert severity="error">{t('youtube.usage.exhausted')}</Alert>}
          <div>
            <Typography>
              {t('youtube.usage.today', {
                used: formatNumber(u.units_used),
                limit: formatNumber(u.daily_limit),
                percent: u.percent,
              })}
            </Typography>
            <LinearProgress
              variant="determinate"
              value={u.percent}
              aria-label={t('youtube.usage.today_aria')}
              color={u.percent >= 90 ? 'error' : 'primary'}
            />
          </div>
          {u.search_exhausted && (
            <Alert severity="warning">{t('youtube.usage.search_exhausted')}</Alert>
          )}
          <div>
            <Typography>
              {t('youtube.usage.searches_today', {
                used: formatNumber(u.searches_used),
                limit: formatNumber(u.search_limit),
              })}
            </Typography>
            <LinearProgress
              variant="determinate"
              value={Math.min(100, u.search_limit ? (u.searches_used * 100) / u.search_limit : 100)}
              aria-label={t('youtube.usage.searches_aria')}
              color={u.search_exhausted ? 'warning' : 'primary'}
            />
            <Hint>
              {t('youtube.usage.resets')} <Timestamp value={u.next_reset_at} /> ·{' '}
              {t('youtube.usage.separate')}
            </Hint>
          </div>
        </>
      )}
      footer={<Hint>{t('youtube.usage.plays_free')}</Hint>}
    />
  );
}

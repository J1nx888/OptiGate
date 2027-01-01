import Box from '@mui/material/Box';
import LinearProgress from '@mui/material/LinearProgress';
import { useTranslation } from 'react-i18next';

import { UNLIMITED } from '@/api/endpoints/awayFromHome';
import type { PhoneTimeToday } from '@/api/endpoints/home';
import { Hint } from '@/components/SectionCard';

import { UsageOff } from './UsageOff';
import { useDurationText } from './useDurationText';

const FULL = 100;

/** What a child used of today's phone time, or that a phone can't count it. */
export function PhoneTime({ name, today }: { name: string; today: PhoneTimeToday }) {
  const { t } = useTranslation('home');
  const duration = useDurationText();
  const used = duration(today.used);
  if (today.not_counting.length > 0) {
    return today.not_counting.map((phone) => <UsageOff key={phone.id} phone={phone} />);
  }
  if (today.minutes === null || today.extra >= UNLIMITED) {
    return <Hint>{t('children.phone_no_limit', { used })}</Hint>;
  }
  const limit = today.minutes + today.extra;
  return (
    <Box>
      <Hint>{t('children.phone_limit', { used, limit: duration(limit) })}</Hint>
      <LinearProgress
        variant="determinate"
        color={today.used >= limit ? 'error' : 'primary'}
        value={limit > 0 ? Math.min(FULL, Math.round((today.used / limit) * FULL)) : FULL}
        aria-label={t('children.phone_time_aria', { name })}
        sx={{ mt: 0.5, borderRadius: 1 }}
      />
    </Box>
  );
}

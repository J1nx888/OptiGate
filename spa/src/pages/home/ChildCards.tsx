import Box from '@mui/material/Box';
import Card from '@mui/material/Card';
import CardContent from '@mui/material/CardContent';
import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import { useTranslation } from 'react-i18next';

import type { ChildNow } from '@/api/endpoints/home';
import { AppLink } from '@/components/AppLink';
import { Hint, SectionCard } from '@/components/SectionCard';
import { StatusChip } from '@/components/badges';

import { BedtimeOff } from './BedtimeOff';
import { MoreTimeButton } from './MoreTimeButton';
import { PauseButton } from './PauseButton';
import { PhoneTime } from './PhoneTime';
import { RightNow } from './RightNow';

const CARD_WIDTH = 260;

/** Every child, side by side: what is on for them now, their phone time,
 *  and the two things a parent does most. */
export function ChildCards({ people }: { people: ChildNow[] }) {
  const { t } = useTranslation('home');
  if (people.length === 0) {
    return (
      <SectionCard title={t('children.title')}>
        <Hint>{t('children.none')}</Hint>
        <Box>
          <AppLink to="/users">{t('children.add')}</AppLink>
        </Box>
      </SectionCard>
    );
  }
  return (
    <Box
      component="section"
      aria-label={t('children.title')}
      sx={{
        display: 'grid',
        gridTemplateColumns: `repeat(auto-fill, minmax(min(100%, ${String(CARD_WIDTH)}px), 1fr))`,
        gap: 2,
        mb: 2,
      }}
    >
      {people.map((child) => (
        <ChildCard key={child.id} child={child} />
      ))}
    </Box>
  );
}

function ChildCard({ child }: { child: ChildNow }) {
  const { t } = useTranslation('home');
  const { id, name, pause, today } = child;

  return (
    <Card>
      <CardContent sx={{ height: '100%', '&:last-child': { pb: 2 } }}>
        <Stack spacing={1} sx={{ height: '100%' }}>
          <Stack direction="row" spacing={1} sx={{ justifyContent: 'space-between' }}>
            <Typography variant="h6" component="h2" noWrap>
              <AppLink to={`/users/${String(id)}`}>{name}</AppLink>
            </Typography>
            {pause.by && <StatusChip tone="blocked" label={t('children.paused')} />}
          </Stack>
          <RightNow child={child} />
          <BedtimeOff phones={child.phones_screen_time_off} />
          {today && <PhoneTime name={name} today={today} />}
          <Stack
            direction="row"
            useFlexGap
            sx={{ flexWrap: 'wrap', gap: 1, mt: 'auto !important', pt: 1 }}
          >
            <PauseButton child={child} />
            <MoreTimeButton child={child} />
          </Stack>
        </Stack>
      </CardContent>
    </Card>
  );
}

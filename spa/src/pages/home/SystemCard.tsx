import Alert from '@mui/material/Alert';
import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import Typography from '@mui/material/Typography';
import { useTranslation } from 'react-i18next';
import { Link as RouterLink } from 'react-router';

import { devicesApi, type PendingDevice } from '@/api/endpoints/devices';
import type { Home } from '@/api/endpoints/home';
import { useMetaQuery } from '@/api/endpoints/meta';
import { AppLink } from '@/components/AppLink';
import { SectionCard } from '@/components/SectionCard';
import { useHealthAlert } from '@/components/shell/navAlerts';
import { Timestamp } from '@/components/Timestamp';
import { useActionMutation } from '@/hooks/useActionMutation';
import { DEVICE_INVALIDATE } from '@/pages/devices/shared';
import { systemPath } from '@/pages/system/sections';

import { AwayNotSeenBanner } from './AwayNotSeenBanner';
import { CheckinsStoppedBanner } from './CheckinsStoppedBanner';
import { SafetyAlertsBanner } from './SafetyAlertsBanner';
import { UpdateAvailableBanner } from './UpdateAvailableBanner';
import { ListRow, ListRows } from '@/components/rows/ListRow';
import { WholeHouse } from './WholeHouse';
import { WithoutOwnerBanner } from './WithoutOwnerBanner';

/** New devices named here before "See all": a phone that changes its
 *  address can leave many. */
const SHORT_LIST = 5;

/** Whether OptiGate itself is working, devices nobody set up yet, and the
 *  whole house's pause. Without Home's own data (`null`) only the first. */
export function SystemCard({ home }: { home: Home | null }) {
  const { t } = useTranslation('home');
  return (
    <SectionCard title={t('system.title')}>
      <FilteringState />
      <SafetyAlertsBanner />
      <CheckinsStoppedBanner />
      <AwayNotSeenBanner />
      <UpdateAvailableBanner />
      {home && <WithoutOwnerBanner devices={home.without_owner} />}
      {home && home.new_devices.length > 0 && <NewDevices devices={home.new_devices} />}
      {home && <WholeHouse pausedAt={home.household_paused_at} />}
    </SectionCard>
  );
}

/** Off is said by the banner on every page, so it isn't said again. */
function FilteringState() {
  const { t } = useTranslation('home');
  const meta = useMetaQuery().data;
  const health = useHealthAlert();
  if (!meta || meta.interception_off) return null;
  if (!health) return <Alert severity="success">{t('system.working')}</Alert>;
  return (
    <Alert
      severity={health.color}
      action={
        <Button component={RouterLink} to={systemPath('health')} color="inherit" size="small">
          {t('system.open_health')}
        </Button>
      }
    >
      {meta.interception_down ? t('system.not_filtering') : health.text}
    </Alert>
  );
}

function NewDevices({ devices }: { devices: PendingDevice[] }) {
  const { t } = useTranslation('home');
  const dismiss = useActionMutation({
    mutationFn: devicesApi.dismissPending,
    invalidate: DEVICE_INVALIDATE,
  });
  return (
    <Box>
      <Typography variant="subtitle1" component="h3">
        {t('system.new_devices', { count: devices.length })}
      </Typography>
      <ListRows label={t('system.new_devices_aria')}>
        {devices.slice(0, SHORT_LIST).map((device) => {
          const name =
            device.label ?? device.current_hostname ?? device.manufacturer ?? device.mac_address;
          return (
            <ListRow
              key={device.id}
              hint={
                <>
                  {name !== device.mac_address && `${device.mac_address} · `}
                  <Timestamp value={device.created_at} />
                </>
              }
              actions={
                <>
                  <Button
                    size="small"
                    variant="contained"
                    component={RouterLink}
                    to={`/devices/${String(device.id)}`}
                    aria-label={t('system.set_up_aria', { name })}
                  >
                    {t('system.set_up')}
                  </Button>
                  <Button
                    size="small"
                    aria-label={t('system.dismiss_aria', { name })}
                    disabled={dismiss.isPending}
                    onClick={() => {
                      dismiss.mutate(device.id);
                    }}
                  >
                    {t('system.dismiss')}
                  </Button>
                </>
              }
            >
              {name}
            </ListRow>
          );
        })}
      </ListRows>
      {devices.length > SHORT_LIST && (
        <AppLink to="/devices">{t('system.all_devices', { count: devices.length })}</AppLink>
      )}
    </Box>
  );
}

import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import type { CuratedDevice } from '@/api/endpoints/curated';
import { AppLink } from '@/components/AppLink';
import { Hint } from '@/components/SectionCard';
import { sentences } from '@/pages/devices/sentences';
import { ListRow } from '@/components/rows/ListRow';
import { ChangeRow } from '@/components/rows/ChangeRow';
import { DialogButton } from '@/pages/users/DialogButton';

import type { PageText } from './text';

interface Child {
  display_name: string;
  /** The integration is switched on for them. */
  enabled: boolean;
  devices: CuratedDevice[];
}

/** One child: how the integration is for them, in words. */
export function ChildRow({
  person,
  text,
  enabled,
  sayReady = false,
  facts,
  buttons,
  whileOff,
  busy,
  onSwitch,
  children,
}: {
  person: Child;
  text: PageText;
  /** The integration is on for the household. */
  enabled: boolean;
  /** Say so when all their devices are ready, too. */
  sayReady?: boolean;
  /** How it is while it is on for them. */
  facts: (string | false | null)[];
  buttons?: ReactNode;
  /** What a parent can still look at while it is off for them. */
  whileOff?: ReactNode;
  busy: boolean;
  /** Turns it on or off for them, after asking where that matters. */
  onSwitch: (on: boolean) => void;
  /** Their own settings. */
  children?: ReactNode;
}) {
  const { t } = useTranslation('integrations');
  const name = person.display_name;

  // The server switches a child only while the integration is on.
  if (!enabled) {
    return (
      <ListRow
        actions={null}
        hint={person.enabled ? t('page.child_kept') : t('page.child_off_now')}
      >
        {name}
      </ListRow>
    );
  }

  if (!person.enabled) {
    return (
      <ListRow
        hint={text('page.child_off')}
        actions={
          <>
            {whileOff}
            <Button
              size="small"
              variant="outlined"
              disabled={busy}
              aria-label={t('page.turn_on_for', { name })}
              onClick={() => {
                onSwitch(true);
              }}
            >
              {t('page.turn_on')}
            </Button>
          </>
        }
      >
        {name}
      </ListRow>
    );
  }

  const notReady = person.devices.filter((device) => !device.bump_eligible);
  const devices = () => {
    if (person.devices.length === 0) return t('page.no_devices');
    if (notReady.length === person.devices.length) return t('page.no_device_ready');
    if (notReady.length > 0) {
      return t('page.not_ready', { count: notReady.length, total: person.devices.length });
    }
    return sayReady && t('page.all_ready', { count: person.devices.length });
  };
  return (
    <ChangeRow
      title={name}
      state={sentences([t('page.on'), ...facts, devices()])}
      buttons={
        <>
          {notReady.length > 0 && (
            <DialogButton label={t('page.see_why')} title={t('page.not_ready_title', { name })}>
              <NotReady devices={notReady} why={text('page.not_ready')} />
            </DialogButton>
          )}
          {buttons}
        </>
      }
    >
      {children}
      <Box sx={{ mt: 1.5 }}>
        <Button
          size="small"
          color="error"
          disabled={busy}
          onClick={() => {
            onSwitch(false);
          }}
        >
          {t('page.turn_off_for', { name })}
        </Button>
      </Box>
    </ChangeRow>
  );
}

function NotReady({ devices, why }: { devices: CuratedDevice[]; why: string }) {
  return (
    <>
      <Hint>{why}</Hint>
      <Box component="ul" sx={{ pl: 3, mb: 0 }}>
        {devices.map((device) => (
          <li key={device.id}>
            <AppLink to={`/devices/${String(device.id)}`}>{device.label}</AppLink>
          </li>
        ))}
      </Box>
    </>
  );
}

import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import Checkbox from '@mui/material/Checkbox';
import FormControlLabel from '@mui/material/FormControlLabel';
import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import { useTranslation } from 'react-i18next';

import type { PhoneAppChoice, PhoneAppLists } from '@/api/endpoints/awayFromHome';
import { repeatedNames } from '@/components/repeatedNames';
import { Hint } from '@/components/SectionCard';
import { useStateWhile } from '@/hooks/useStateWhile';

// Between a repeated name's package and the phones that have it.
const TAG_SEPARATOR = ' · ';

/** Ticks apps the managed phones reported, for a screen-time list (internal #214
 *  Phase 2 slice 4): a schedule's downtime apps or a person's bedtime apps.
 *  An app already on the list stays offered even when no phone has it now.
 *  Two apps of one name (a Samsung and a Google Calendar) each show their
 *  package and phones beneath it, to tell them apart.
 *  `dirty` says something beside the ticks changed, so Save is offered. */
export function PhoneAppPicker({
  lists,
  label,
  busy,
  dirty = false,
  onSave,
}: {
  lists: PhoneAppLists;
  label: string;
  busy: boolean;
  dirty?: boolean;
  onSave: (packages: string[]) => void;
}) {
  const { t } = useTranslation('away');
  const saved = lists.apps.map((app) => app.package);
  const [chosen, setChosen] = useStateWhile(saved.join(), saved);

  const offered: PhoneAppChoice[] = [
    ...lists.known,
    ...lists.apps.filter((app) => !lists.known.some((k) => k.package === app.package)),
  ];
  const changed =
    dirty || chosen.length !== saved.length || chosen.some((pkg) => !saved.includes(pkg));

  const repeated = repeatedNames(offered.map((app) => app.label));

  const choices =
    offered.length === 0 ? (
      <Hint>{t('screen_time.no_apps')}</Hint>
    ) : (
      <Stack
        role="group"
        aria-label={label}
        direction="row"
        useFlexGap
        sx={{ flexWrap: 'wrap', columnGap: 2 }}
      >
        {offered.map((app) => (
          <FormControlLabel
            key={app.package}
            label={
              repeated.has(app.label) ? (
                <Box>
                  {app.label}
                  <Typography variant="caption" color="text.secondary" sx={{ display: 'block' }}>
                    {[app.package, ...(app.devices ?? [])].join(TAG_SEPARATOR)}
                  </Typography>
                </Box>
              ) : (
                app.label
              )
            }
            title={app.package}
            control={
              <Checkbox
                checked={chosen.includes(app.package)}
                onChange={(e) => {
                  setChosen(
                    e.target.checked
                      ? [...chosen, app.package]
                      : chosen.filter((pkg) => pkg !== app.package),
                  );
                }}
              />
            }
          />
        ))}
      </Stack>
    );

  if (offered.length === 0 && !changed) {
    return choices;
  }

  return (
    <Stack spacing={1}>
      {choices}
      <Box>
        <Button
          variant="contained"
          disabled={busy || !changed}
          onClick={() => {
            onSave(chosen);
          }}
        >
          {t('screen_time.save')}
        </Button>
      </Box>
    </Stack>
  );
}

import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';

import { Hint } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useStateWhile } from '@/hooks/useStateWhile';

import { twitchApi, twitchKeys, type TwitchSettingName, type TwitchView } from './api';
import { useTwitchText } from './text';

const FIELDS: TwitchSettingName[] = ['alert_streams', 'alert_days'];

/** How many refused streams of a channel, in how many days, raise an alert. */
export function AlertForm({ view }: { view: TwitchView }) {
  const t = useTwitchText();
  const [settings, setSettings] = useStateWhile(JSON.stringify(view.settings), view.settings);
  const save = useActionMutation({
    mutationFn: twitchApi.saveSettings,
    invalidate: [twitchKeys.view],
  });
  return (
    <Stack spacing={1.5}>
      <Hint>{t('settings.alert_hint')}</Hint>
      <Stack
        component="form"
        spacing={1.5}
        aria-label={t('settings.alert_title')}
        sx={{ alignItems: 'flex-start' }}
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate(settings);
        }}
      >
        {FIELDS.map((name) => (
          <TextField
            key={name}
            type="number"
            size="small"
            label={t(`settings.fields.${name}`)}
            value={settings[name]}
            slotProps={{ htmlInput: view.setting_limits[name] }}
            helperText={t('settings.range', view.setting_limits[name])}
            onChange={(e) => {
              setSettings({ ...settings, [name]: Number(e.target.value) });
            }}
            sx={{ width: 220 }}
          />
        ))}
        <Button type="submit" variant="outlined" disabled={save.isPending}>
          {t('settings.save_settings')}
        </Button>
      </Stack>
    </Stack>
  );
}

import Alert from '@mui/material/Alert';
import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import { useTranslation } from 'react-i18next';

import {
  type YouTubeSettingName,
  type YouTubeView,
  youtubeApi,
  youtubeKeys,
} from '@/api/endpoints/youtube';
import { Hint } from '@/components/SectionCard';
import { Timestamp } from '@/components/Timestamp';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useStateWhile } from '@/hooks/useStateWhile';
import { formatNumber } from '@/i18n/formatNumber';

const FIELDS: YouTubeSettingName[] = [
  'quota_daily_limit',
  'search_quota_daily',
  'sync_interval_hours',
  'search_retention_days',
  'channel_video_limit',
];

/** Wide enough for the longest label. */
const FIELD_WIDTH = 320;

/** Google's daily allowance, how often OptiGate looks for new videos, and
 *  how much it keeps. */
export function LimitsForm({ view }: { view: YouTubeView }) {
  const { t } = useTranslation('integrations');
  const [settings, setSettings] = useStateWhile(JSON.stringify(view.settings), view.settings);
  const invalidate = [youtubeKeys.view, youtubeKeys.usage];
  const save = useActionMutation({ mutationFn: youtubeApi.saveSettings, invalidate });
  const sync = useActionMutation({ mutationFn: youtubeApi.syncNow, invalidate });
  return (
    <Stack spacing={2} sx={{ pt: 1 }}>
      <Stack
        component="form"
        spacing={1.5}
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
            label={t(`youtube.settings.fields.${name}`)}
            value={settings[name]}
            slotProps={{
              htmlInput: {
                min: view.setting_limits[name].min,
                max: view.setting_limits[name].max,
              },
            }}
            helperText={t('youtube.settings.range', {
              min: formatNumber(view.setting_limits[name].min),
              max: formatNumber(view.setting_limits[name].max),
            })}
            sx={{ maxWidth: { sm: FIELD_WIDTH } }}
            onChange={(e) => {
              setSettings({ ...settings, [name]: Number(e.target.value) });
            }}
          />
        ))}
        <Button
          type="submit"
          variant="outlined"
          disabled={save.isPending}
          sx={{ alignSelf: 'flex-start' }}
        >
          {t('youtube.settings.save')}
        </Button>
      </Stack>
      <Stack direction="row" spacing={1} sx={{ alignItems: 'center', flexWrap: 'wrap' }}>
        <Button
          variant="outlined"
          disabled={!view.api_key_set || sync.isPending}
          onClick={() => {
            sync.mutate();
          }}
        >
          {t('youtube.settings.sync_now')}
        </Button>
        <Hint component="span">
          {t('youtube.settings.last_sync')} <Timestamp value={view.sync.last_sync_at} />
        </Hint>
      </Stack>
      {view.sync.last_error && <Alert severity="warning">{view.sync.last_error}</Alert>}
    </Stack>
  );
}

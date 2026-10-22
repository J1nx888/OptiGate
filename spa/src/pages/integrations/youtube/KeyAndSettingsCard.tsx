import Alert from '@mui/material/Alert';
import Button from '@mui/material/Button';
import Link from '@mui/material/Link';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import {
  type YouTubeSettingName,
  type YouTubeSettings,
  type YouTubeView,
  youtubeApi,
  youtubeKeys,
} from '@/api/endpoints/youtube';
import { PatternText } from '@/components/PatternText';
import { Hint, SectionCard } from '@/components/SectionCard';
import { Timestamp } from '@/components/Timestamp';
import { useActionMutation } from '@/hooks/useActionMutation';

import { KeyForm } from './KeyForm';

const FIELDS: YouTubeSettingName[] = [
  'quota_daily_limit',
  'search_quota_daily',
  'sync_interval_hours',
  'search_retention_days',
  'channel_video_limit',
];

export function KeyAndSettingsCard({ view }: { view: YouTubeView }) {
  const { t } = useTranslation('integrations');
  const [settings, setSettings] = useState<YouTubeSettings>(view.settings);
  const invalidate = [youtubeKeys.view, youtubeKeys.usage];
  const save = useActionMutation({ mutationFn: youtubeApi.saveSettings, invalidate });
  const sync = useActionMutation({ mutationFn: youtubeApi.syncNow, invalidate });
  return (
    <SectionCard title={t('youtube.settings.title')}>
      <Stack spacing={2}>
        <Alert severity={view.api_key_set ? 'success' : 'info'}>
          {view.api_key_set ? t('youtube.settings.key_set') : t('youtube.settings.key_missing')}
        </Alert>
        <KeyForm keySet={view.api_key_set} />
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
              helperText={t('youtube.settings.range', view.setting_limits[name])}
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
        <Hint>
          {t('youtube.settings.watch_url')} <Link href={view.watch_url}>{view.watch_url}</Link>
        </Hint>
        {view.required_domains.map((d) => (
          <Hint key={d.id}>
            {t('youtube.settings.required_domain')}{' '}
            <PatternText display={d.pattern_display} isRegex={d.is_regex} /> ({d.mode})
          </Hint>
        ))}
      </Stack>
    </SectionCard>
  );
}

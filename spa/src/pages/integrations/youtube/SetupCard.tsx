import Alert from '@mui/material/Alert';
import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import Typography from '@mui/material/Typography';
import { useTranslation } from 'react-i18next';

import { type YouTubeView, youtubeApi, youtubeKeys } from '@/api/endpoints/youtube';
import { Hint, SectionCard } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';

import { KeyForm } from './KeyForm';

/** The whole page while the integration is off (the default): what it is,
 *  what turning it on does and doesn't change, the API key, and the one
 *  deliberate button that turns it on. Nothing is enforced until then. */
export function SetupCard({ view }: { view: YouTubeView }) {
  const { t } = useTranslation(['integrations', 'common']);
  const confirm = useConfirm();
  const turnOn = useActionMutation({
    mutationFn: youtubeApi.setEnabled,
    invalidate: [youtubeKeys.view, youtubeKeys.usage],
  });
  const kept = view.channels.length + view.videos.length;
  // People who were switched on the last time it was on are on again.
  const people = view.people.filter((p) => p.enabled).length;
  const agreeAndTurnOn = async () => {
    const ok = await confirm({
      title: t('youtube.setup.confirm.title'),
      body: t('youtube.setup.confirm.body'),
      points: [
        people === 0
          ? t('youtube.setup.confirm.people_none')
          : t('youtube.setup.confirm.people', { count: people }),
        t('youtube.setup.confirm.not_signed_out'),
        t('youtube.setup.confirm.others'),
      ],
      confirmLabel: t('common:confirm.agree'),
      destructive: false,
    });
    if (ok) turnOn.mutate(true);
  };
  return (
    <SectionCard title={t('youtube.title')}>
      <Alert severity="info">{t('youtube.setup.off')}</Alert>
      <Typography>{t('youtube.setup.what')}</Typography>
      <Box component="ul" sx={{ m: 0, pl: 3, '& li': { mb: 0.5 } }}>
        <li>{t('youtube.setup.effect_people')}</li>
        <li>{t('youtube.setup.effect_others')}</li>
        <li>{t('youtube.setup.effect_kids')}</li>
        <li>{t('youtube.setup.effect_blocks')}</li>
      </Box>
      <Typography variant="subtitle2" component="h3">
        {t('youtube.setup.step_key')}
      </Typography>
      {view.api_key_set ? (
        <Alert severity="success">{t('youtube.settings.key_set')}</Alert>
      ) : (
        <Hint>{t('youtube.setup.needs_key')}</Hint>
      )}
      <KeyForm keySet={view.api_key_set} />
      <Typography variant="subtitle2" component="h3">
        {t('youtube.setup.step_on')}
      </Typography>
      {kept > 0 && <Hint>{t('youtube.setup.kept', { count: kept })}</Hint>}
      <Box>
        <Button
          variant="contained"
          disabled={!view.api_key_set || turnOn.isPending}
          onClick={() => void agreeAndTurnOn()}
        >
          {t('youtube.setup.turn_on')}
        </Button>
      </Box>
    </SectionCard>
  );
}

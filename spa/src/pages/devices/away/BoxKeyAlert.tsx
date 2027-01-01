import Alert from '@mui/material/Alert';
import AlertTitle from '@mui/material/AlertTitle';
import Button from '@mui/material/Button';
import Typography from '@mui/material/Typography';
import { useTranslation } from 'react-i18next';

import { AWAY_INVALIDATE, awayApi } from '@/api/endpoints/awayFromHome';
import { AtHomeOnly } from '@/components/AtHomeOnly';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';

/** The box can't open its own key (internal #819): what to do about it. */
export function BoxKeyAlert() {
  const { t } = useTranslation('away');
  const confirm = useConfirm();
  const make = useActionMutation({ mutationFn: awayApi.makeBoxKey, invalidate: AWAY_INVALIDATE });
  const ask = async () => {
    const ok = await confirm({
      title: t('key.confirm.title'),
      body: t('key.confirm.body'),
      points: [t('key.confirm.point_1'), t('key.confirm.point_2')],
      confirmLabel: t('key.confirm.confirm'),
      destructive: true,
    });
    if (ok) make.mutate(undefined);
  };
  return (
    <Alert severity="error" sx={{ mb: 2 }}>
      <AlertTitle>{t('key.title')}</AlertTitle>
      <Typography variant="body2">{t('key.what')}</Typography>
      <Typography variant="body2" sx={{ my: 1 }}>
        {t('key.backup')}
      </Typography>
      <AtHomeOnly>
        <Button
          color="error"
          variant="outlined"
          disabled={make.isPending}
          onClick={() => void ask()}
        >
          {t('key.make')}
        </Button>
      </AtHomeOnly>
    </Alert>
  );
}

import Button from '@mui/material/Button';
import Dialog from '@mui/material/Dialog';
import DialogActions from '@mui/material/DialogActions';
import DialogContent from '@mui/material/DialogContent';
import DialogTitle from '@mui/material/DialogTitle';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import { AWAY_INVALIDATE, awayApi, UNLIMITED } from '@/api/endpoints/awayFromHome';
import type { ChildNow } from '@/api/endpoints/home';
import { Hint } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { GrantChoices } from '@/pages/devices/GrantChoices';

/** Adds to today's phone time, on all of a child's managed phones. There
 *  only while a limit applies to them today. */
export function MoreTimeButton({ child }: { child: ChildNow }) {
  const { t } = useTranslation('home');
  const [addingTime, setAddingTime] = useState(false);
  const { name, phone_id: phone, today } = child;
  const limited = today !== null && today.minutes !== null && today.extra < UNLIMITED;
  if (phone === null || !limited) return null;

  return (
    <>
      <Button
        size="small"
        variant="outlined"
        aria-label={t('children.more_time_aria', { name })}
        onClick={() => {
          setAddingTime(true);
        }}
      >
        {t('children.more_time')}
      </Button>
      {addingTime && (
        <MoreTime
          name={name}
          phone={phone}
          onClose={() => {
            setAddingTime(false);
          }}
        />
      )}
    </>
  );
}

function MoreTime({ name, phone, onClose }: { name: string; phone: number; onClose: () => void }) {
  const { t } = useTranslation(['home', 'away', 'common']);
  const add = useActionMutation({
    mutationFn: awayApi.addTime,
    invalidate: AWAY_INVALIDATE,
    onSuccess: onClose,
  });
  return (
    <Dialog open onClose={onClose} aria-labelledby="more-time-title">
      <DialogTitle id="more-time-title">{t('children.more_time_title', { name })}</DialogTitle>
      <DialogContent>
        <Hint sx={{ mb: 2 }}>{t('children.more_time_hint', { name })}</Hint>
        <GrantChoices
          primary
          name={t('children.more_time_title', { name })}
          busy={add.isPending}
          label={(minutes) => t('away:limits.add', { minutes })}
          onGrant={(minutes) => {
            add.mutate({ deviceId: phone, pkg: null, minutes });
          }}
        />
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>{t('common:actions.cancel')}</Button>
      </DialogActions>
    </Dialog>
  );
}

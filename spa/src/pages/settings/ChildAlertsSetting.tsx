import Alert from '@mui/material/Alert';
import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import Checkbox from '@mui/material/Checkbox';
import Dialog from '@mui/material/Dialog';
import DialogActions from '@mui/material/DialogActions';
import DialogContent from '@mui/material/DialogContent';
import DialogContentText from '@mui/material/DialogContentText';
import DialogTitle from '@mui/material/DialogTitle';
import FormControl from '@mui/material/FormControl';
import FormControlLabel from '@mui/material/FormControlLabel';
import FormGroup from '@mui/material/FormGroup';
import FormLabel from '@mui/material/FormLabel';
import Radio from '@mui/material/Radio';
import RadioGroup from '@mui/material/RadioGroup';
import Stack from '@mui/material/Stack';
import { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';

import {
  type AlertText,
  KIDS_ALERTS_INVALIDATE,
  type KidsAlertsView,
  kidsAlertsApi,
  useKidsAlertsQuery,
} from '@/api/endpoints/kidsAlerts';
import { StatusChip } from '@/components/badges';
import { BusyButton } from '@/components/BusyButton';
import { QueryState } from '@/components/QueryState';
import { Hint } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';

const TEXTS: AlertText[] = ['title', 'generic'];

function useSaveAlerts(onSuccess?: () => void) {
  return useActionMutation({
    mutationFn: kidsAlertsApi.save,
    invalidate: KIDS_ALERTS_INVALIDATE,
    onSuccess,
  });
}

/** What switching on means, then who to switch on for: still one step
 *  (internal #265). */
function TurnOnDialog({
  view,
  open,
  onClose,
}: {
  view: KidsAlertsView;
  open: boolean;
  onClose: () => void;
}) {
  const { t } = useTranslation(['settings', 'common']);
  const titleId = useId();
  const peopleId = useId();
  const [ticked, setTicked] = useState<number[]>(() =>
    view.people.filter((p) => p.on).map((p) => p.id),
  );
  const save = useSaveAlerts(onClose);
  const tick = (id: number, on: boolean) => {
    setTicked((now) => (on ? [...now, id] : now.filter((other) => other !== id)));
  };
  return (
    <Dialog open={open} onClose={onClose} aria-labelledby={titleId} fullWidth maxWidth="sm">
      <DialogTitle id={titleId}>{t('kids_alerts.on.title')}</DialogTitle>
      <DialogContent>
        <Stack spacing={2}>
          <DialogContentText component="ul" sx={{ m: 0, pl: 3, '& li': { mb: 0.75 } }}>
            <li>{t('kids_alerts.on.push_service')}</li>
            <li>{t('kids_alerts.on.allow')}</li>
            <li>{t('kids_alerts.on.lock_screen')}</li>
            <li>{t('kids_alerts.on.quiet')}</li>
          </DialogContentText>
          <FormControl component="fieldset">
            <FormLabel component="legend" id={peopleId}>
              {t('kids_alerts.on.people')}
            </FormLabel>
            {view.people.length === 0 ? (
              <Hint>{t('kids_alerts.on.nobody')}</Hint>
            ) : (
              <FormGroup aria-labelledby={peopleId}>
                {view.people.map((p) => (
                  <FormControlLabel
                    key={p.id}
                    label={p.name}
                    control={
                      <Checkbox
                        checked={ticked.includes(p.id)}
                        onChange={(e) => {
                          tick(p.id, e.target.checked);
                        }}
                      />
                    }
                  />
                ))}
              </FormGroup>
            )}
          </FormControl>
        </Stack>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>{t('common:actions.cancel')}</Button>
        <BusyButton
          variant="contained"
          disabled={ticked.length === 0}
          busy={save.isPending}
          busyLabel={t('kids_alerts.on.busy')}
          onClick={() => {
            save.mutate({ enabled: true, text: view.text, people: ticked });
          }}
        >
          {t('kids_alerts.on.confirm')}
        </BusyButton>
      </DialogActions>
    </Dialog>
  );
}

function OnState({ view }: { view: KidsAlertsView }) {
  const { t } = useTranslation('settings');
  const textId = useId();
  const save = useSaveAlerts();
  const on = view.people.filter((p) => p.on);
  const devices = on.reduce((sum, p) => sum + p.devices_on, 0);
  return (
    <>
      <div>
        <StatusChip tone="allowed" label={t('kids_alerts.status_on')} />
      </div>
      <FormControl>
        <FormLabel id={textId}>{t('kids_alerts.text_label')}</FormLabel>
        <RadioGroup
          aria-labelledby={textId}
          value={view.text}
          onChange={(e) => {
            save.mutate({
              enabled: true,
              text: e.target.value as AlertText,
              people: on.map((p) => p.id),
            });
          }}
        >
          {TEXTS.map((text) => (
            <FormControlLabel
              key={text}
              value={text}
              disabled={save.isPending}
              control={<Radio />}
              label={t(`kids_alerts.texts.${text}`)}
            />
          ))}
        </RadioGroup>
      </FormControl>
      <Hint>
        {on.length === 0
          ? t('kids_alerts.on_for_nobody')
          : t('kids_alerts.on_for', {
              names: on.map((p) => p.name).join(', '),
              count: devices,
            })}
      </Hint>
    </>
  );
}

function KidsAlertsBody({ view }: { view: KidsAlertsView }) {
  const { t } = useTranslation(['settings', 'common']);
  const confirm = useConfirm();
  const [dialogOpen, setDialogOpen] = useState(false);
  const save = useSaveAlerts();
  const devices = view.people.reduce((sum, p) => sum + p.devices_on, 0);

  const turnOff = async () => {
    const ok = await confirm({
      title: t('kids_alerts.off.title'),
      body: t('kids_alerts.off.body', { count: devices }),
      points: [t('kids_alerts.off.list_kept'), t('kids_alerts.off.again')],
      confirmLabel: t('common:confirm.agree'),
    });
    if (ok) save.mutate({ enabled: false, text: view.text, people: [] });
  };

  return (
    <>
      <Hint>{t('kids_alerts.what')}</Hint>
      {view.enabled ? (
        <>
          <OnState view={view} />
          <Box>
            <Button color="error" disabled={save.isPending} onClick={() => void turnOff()}>
              {t('kids_alerts.off.button')}
            </Button>
          </Box>
        </>
      ) : (
        <>
          <Alert severity="info">{t('kids_alerts.status_off')}</Alert>
          <Box>
            <Button
              variant="contained"
              onClick={() => {
                setDialogOpen(true);
              }}
            >
              {t('kids_alerts.on.button')}
            </Button>
          </Box>
        </>
      )}
      {dialogOpen && (
        <TurnOnDialog
          view={view}
          open
          onClose={() => {
            setDialogOpen(false);
          }}
        />
      )}
    </>
  );
}

/** Alerts on the children's devices, for the whole household. */
export function ChildAlertsSetting() {
  const query = useKidsAlertsQuery();
  return <QueryState query={query}>{(view) => <KidsAlertsBody view={view} />}</QueryState>;
}

import Alert from '@mui/material/Alert';
import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import Checkbox from '@mui/material/Checkbox';
import Dialog from '@mui/material/Dialog';
import DialogActions from '@mui/material/DialogActions';
import DialogContent from '@mui/material/DialogContent';
import DialogTitle from '@mui/material/DialogTitle';
import FormControlLabel from '@mui/material/FormControlLabel';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import Typography from '@mui/material/Typography';
import { type ReactNode, useId, useState } from 'react';
import { useTranslation } from 'react-i18next';

import {
  ADMIN_PHONES_INVALIDATE,
  type AdminPhone,
  type AdminPhonesReady,
  type AdminPhonesView,
  adminPhonesApi,
  type IssuedAdminPhone,
  useAdminPhonesQuery,
} from '@/api/endpoints/adminPhones';
import { useRemote } from '@/auth/useRemote';
import { AtHomeOnlyNote } from '@/components/AtHomeOnly';
import { QueryState } from '@/components/QueryState';
import { Hint, SectionCard } from '@/components/SectionCard';
import { Timestamp } from '@/components/Timestamp';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';
import { ListRows } from '@/components/rows/ListRow';
import { ChangeRow } from '@/components/rows/ChangeRow';

import { VpnQrDialog } from './QrDialog';

const NAME_MAX = 40;
const READY_KEYS: (keyof AdminPhonesReady)[] = [
  'away_on',
  'endpoint_set',
  'alerts_set',
  'dashboard_reachable',
];

/** An admin phone's VPN setup (internal #247). */
function AdminQrDialog({
  name,
  issued,
  onClose,
}: {
  name: string;
  issued: IssuedAdminPhone;
  onClose: () => void;
}) {
  const { t } = useTranslation('away');
  return (
    <VpnQrDialog
      title={t('admin.qr.title', { name })}
      alt={t('admin.qr.alt')}
      steps={[
        t('admin.qr.step_import'),
        t('admin.qr.step_no_lockdown'),
        t('admin.qr.step_ca'),
        t('admin.qr.step_bookmark', { address: issued.dashboard }),
        t('admin.qr.step_password'),
      ]}
      warning={t('admin.qr.warning')}
      issued={issued}
      onClose={onClose}
    />
  );
}

/** Asks for the new phone's name. */
function AddPhoneDialog({
  onAdd,
  onClose,
  busy,
}: {
  onAdd: (name: string) => void;
  onClose: () => void;
  busy: boolean;
}) {
  const { t } = useTranslation('away');
  const titleId = useId();
  const [name, setName] = useState('');
  const [error, setError] = useState('');
  const submit = () => {
    const trimmed = name.trim();
    if (!trimmed) {
      setError(t('admin.add.name_required'));
      return;
    }
    onAdd(trimmed);
  };
  return (
    <Dialog open onClose={onClose} aria-labelledby={titleId} fullWidth maxWidth="xs">
      <form
        noValidate
        onSubmit={(e) => {
          e.preventDefault();
          submit();
        }}
      >
        <DialogTitle id={titleId}>{t('admin.add.title')}</DialogTitle>
        <DialogContent>
          <TextField
            fullWidth
            margin="dense"
            label={t('admin.add.name')}
            placeholder={t('admin.add.placeholder')}
            value={name}
            error={error !== ''}
            helperText={error || t('admin.add.name_hint')}
            slotProps={{ htmlInput: { maxLength: NAME_MAX } }}
            onChange={(e) => {
              setName(e.target.value);
              setError('');
            }}
          />
        </DialogContent>
        <DialogActions>
          <Button onClick={onClose}>{t('admin.add.cancel')}</Button>
          <Button type="submit" variant="contained" disabled={busy}>
            {t('admin.add.submit')}
          </Button>
        </DialogActions>
      </form>
    </Dialog>
  );
}

function ReadyList({ ready }: { ready: AdminPhonesReady }) {
  const { t } = useTranslation('away');
  return (
    <Box component="ul" aria-label={t('admin.ready.aria')} sx={{ m: 0, pl: 3 }}>
      {READY_KEYS.map((key) => (
        <li key={key}>
          <Typography variant="body2" color={ready[key] ? 'text.secondary' : 'error'}>
            {ready[key] ? t('admin.ready.ok') : t('admin.ready.missing')} {t(`admin.ready.${key}`)}
          </Typography>
        </li>
      ))}
    </Box>
  );
}

/** One phone: whether it connects, and when someone last signed in on it. */
function PhoneRow({
  phone,
  on,
  awayOn,
  children,
}: {
  phone: AdminPhone;
  /** "Open this dashboard from your phones" is. */
  on: boolean;
  /** Protection away from home, whose tunnel they use, is. */
  awayOn: boolean;
  /** What can be done to it. */
  children: ReactNode;
}) {
  const { t } = useTranslation('away');
  const where = phone.at_home ? t('admin.phones.at_home') : t('admin.phones.away');
  const opens = (
    <>
      {t(on ? 'admin.phones.opens' : 'admin.phones.opens_not')}{' '}
      {phone.last_handshake_at ? where : t('admin.phones.never')}.
    </>
  );
  return (
    <ChangeRow title={phone.name} state={awayOn ? opens : t('admin.phones.opens_not_away')}>
      <Stack spacing={1}>
        <Hint component="div">
          <div>{t('admin.phones.address', { address: phone.address })}</div>
          <div>
            {t('admin.phones.connected')}{' '}
            <Timestamp value={phone.last_handshake_at} empty={t('admin.phones.never_connected')} />
          </div>
          <div>
            {t('admin.phones.last_sign_in')}{' '}
            <Timestamp value={phone.last_sign_in_at} empty={t('admin.phones.never_signed_in')} />
          </div>
        </Hint>
        <AtHomeOnlyNote />
        <Stack direction="row" spacing={1}>
          {children}
        </Stack>
      </Stack>
    </ChangeRow>
  );
}

function OwnPhones({ view }: { view: AdminPhonesView }) {
  const { t } = useTranslation('away');
  const confirm = useConfirm();
  // Adding a phone, a new QR code and turning admin phones on work only
  // from the home network; removing phones and turning them off work
  // anywhere, so a lost phone can be cut off (webapi/remote_policy.py).
  const remote = useRemote();
  const [adding, setAdding] = useState(false);
  const [issued, setIssued] = useState<{ name: string; config: IssuedAdminPhone } | null>(null);
  const invalidate = ADMIN_PHONES_INVALIDATE;
  const turnOn = useActionMutation({ mutationFn: adminPhonesApi.turnOn, invalidate });
  const turnOff = useActionMutation({ mutationFn: adminPhonesApi.turnOff, invalidate });
  const add = useActionMutation({
    mutationFn: adminPhonesApi.add,
    invalidate,
    onSuccess: (result, name) => {
      setAdding(false);
      setIssued({ name, config: result });
    },
  });
  const newQr = useActionMutation({
    mutationFn: ({ id }: { id: number; name: string }) => adminPhonesApi.newQr(id),
    invalidate,
    onSuccess: (result, vars) => {
      setIssued({ name: vars.name, config: result });
    },
  });
  const remove = useActionMutation({ mutationFn: adminPhonesApi.remove, invalidate });
  const removeAll = useActionMutation({ mutationFn: adminPhonesApi.removeAll, invalidate });
  const busy =
    turnOn.isPending ||
    turnOff.isPending ||
    add.isPending ||
    newQr.isPending ||
    remove.isPending ||
    removeAll.isPending;
  const allReady = READY_KEYS.every((key) => view.ready[key]);

  const askNewQr = async (phone: AdminPhone) => {
    const ok = await confirm({
      title: t('admin.new_qr_confirm.title', { name: phone.name }),
      body: t('admin.new_qr_confirm.body'),
      confirmLabel: t('admin.new_qr_confirm.confirm'),
    });
    if (ok) newQr.mutate({ id: phone.id, name: phone.name });
  };
  const askRemove = async (phone: AdminPhone) => {
    const ok = await confirm({
      title: t('admin.remove_confirm.title', { name: phone.name }),
      body: t('admin.remove_confirm.body'),
      confirmLabel: t('admin.remove_confirm.confirm'),
    });
    if (ok) remove.mutate(phone.id);
  };
  const askRemoveAll = async () => {
    const ok = await confirm({
      title: t('admin.remove_all_confirm.title'),
      body: t('admin.remove_all_confirm.body'),
      confirmLabel: t('admin.remove_all_confirm.confirm'),
    });
    if (ok) removeAll.mutate(undefined);
  };

  return (
    <SectionCard
      title={t('admin.title')}
      actions={
        <Button
          variant="contained"
          size="small"
          disabled={busy || remote || !view.ready.away_on || !view.ready.endpoint_set}
          onClick={() => {
            setAdding(true);
          }}
        >
          {t('admin.add.button')}
        </Button>
      }
    >
      <Hint>{t('admin.what')}</Hint>
      <ListRows label={t('admin.title')}>
        {view.phones.map((phone) => (
          <PhoneRow key={phone.id} phone={phone} on={view.enabled} awayOn={view.ready.away_on}>
            <Button
              size="small"
              disabled={busy || remote}
              aria-label={t('admin.phones.new_qr_for', { name: phone.name })}
              onClick={() => void askNewQr(phone)}
            >
              {t('admin.phones.new_qr')}
            </Button>
            <Button
              size="small"
              color="error"
              disabled={busy}
              aria-label={t('admin.phones.remove_for', { name: phone.name })}
              onClick={() => void askRemove(phone)}
            >
              {t('admin.phones.remove')}
            </Button>
          </PhoneRow>
        ))}
        <ChangeRow title={t('admin.switch')} state={t(view.enabled ? 'admin.on' : 'admin.off')}>
          <Stack spacing={1.5}>
            <AtHomeOnlyNote />
            <FormControlLabel
              control={
                <Checkbox
                  checked={view.enabled}
                  disabled={busy || (!view.enabled && (remote || !allReady))}
                  onChange={(e) => {
                    if (e.target.checked) turnOn.mutate(undefined);
                    else turnOff.mutate(undefined);
                  }}
                />
              }
              label={t('admin.switch')}
            />
            <Alert severity="warning">{t('admin.warning')}</Alert>
            <ReadyList ready={view.ready} />
            {view.address && <Hint>{t('admin.bookmark', { address: view.address })}</Hint>}
            {view.phones.length > 0 && (
              <div>
                <Button color="error" disabled={busy} onClick={() => void askRemoveAll()}>
                  {t('admin.remove_all')}
                </Button>
              </div>
            )}
          </Stack>
        </ChangeRow>
      </ListRows>
      {view.phones.length === 0 && <Hint>{t('admin.phones.empty')}</Hint>}
      {adding && (
        <AddPhoneDialog
          busy={add.isPending}
          onAdd={(name) => {
            add.mutate(name);
          }}
          onClose={() => {
            setAdding(false);
          }}
        />
      )}
      {issued && (
        <AdminQrDialog
          name={issued.name}
          issued={issued.config}
          onClose={() => {
            setIssued(null);
            // The config holds the phone's private key: drop the mutations'
            // copies too, not only the dialog's (internal #463).
            add.reset();
            newQr.reset();
          }}
        />
      )}
    </SectionCard>
  );
}

/** The parents' own phones, which manage OptiGate over the same tunnel, at
 *  home and away (internal #247). */
export function OwnPhonesCard() {
  const query = useAdminPhonesQuery();
  return <QueryState query={query}>{(view) => <OwnPhones view={view} />}</QueryState>;
}

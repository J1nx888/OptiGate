import Alert from '@mui/material/Alert';
import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import Switch from '@mui/material/Switch';
import Typography from '@mui/material/Typography';
import { useTranslation } from 'react-i18next';

import {
  type CrunchyrollPerson,
  type CrunchyrollView,
  crunchyrollApi,
  integrationKeys,
} from '@/api/endpoints/integrations';
import { userKeys } from '@/api/endpoints/users';
import { StatusChip } from '@/components/badges';
import { type Column, DataTable } from '@/components/DataTable';
import { Hint, SectionCard } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';

import { devicesColumn } from './devicesColumn';

const INVALIDATE = [integrationKeys.crunchyroll, userKeys.all];

/** The household switch (internal #172). Every change goes through a popup that
 *  says what will happen, with this household's own numbers, and that the
 *  admin has to agree to. */
function useHouseholdSwitch(view: CrunchyrollView) {
  const { t } = useTranslation(['integrations', 'common']);
  const confirm = useConfirm();
  const mutation = useActionMutation({
    mutationFn: crunchyrollApi.setEnabled,
    invalidate: INVALIDATE,
  });
  const managed = view.users.filter((u) => u.enabled);
  const nothingApproved = managed.filter((u) => u.shows === 0).map((u) => u.display_name);
  const blocked = view.devices_blocked;

  const turnOn = async () => {
    const points = [
      t('crunchyroll.switch.on.decrypted', { count: view.devices_decrypted }),
      managed.length === 0
        ? t('crunchyroll.switch.on.nobody')
        : t('crunchyroll.switch.on.people', { count: managed.length }),
      ...(nothingApproved.length > 0
        ? [
            t('crunchyroll.switch.on.nothing_approved', {
              count: nothingApproved.length,
              names: nothingApproved.join(', '),
            }),
          ]
        : []),
      blocked.length > 0
        ? t('crunchyroll.switch.on.blocked', { count: blocked.length, names: blocked.join(', ') })
        : t('crunchyroll.switch.on.blocked_none'),
      t('crunchyroll.switch.on.not_signed_out'),
      t('crunchyroll.switch.on.support_sites'),
      ...(view.has_stash ? [t('crunchyroll.switch.on.settings_back')] : []),
    ];
    const ok = await confirm({
      title: t('crunchyroll.switch.on.title'),
      body: t('crunchyroll.switch.on.body'),
      points,
      confirmLabel: t('common:confirm.agree'),
      destructive: false,
    });
    if (ok) mutation.mutate(true);
  };

  const turnOff = async () => {
    const ok = await confirm({
      title: t('crunchyroll.switch.off.title'),
      body: t('crunchyroll.switch.off.body', {
        people: managed.length,
        devices: view.devices_decrypted,
      }),
      points: [
        t('crunchyroll.switch.off.checks_stop'),
        t('crunchyroll.switch.off.not_signed_out'),
        blocked.length > 0
          ? t('crunchyroll.switch.off.unblocked', { count: blocked.length })
          : t('crunchyroll.switch.off.unblocked_none'),
        t('crunchyroll.switch.off.ordinary_rules'),
        t('crunchyroll.switch.off.kept', { count: view.series.length }),
      ],
      confirmLabel: t('common:confirm.agree'),
    });
    if (ok) mutation.mutate(false);
  };

  return { turnOn, turnOff, pending: mutation.isPending };
}

/** The whole page while the integration is off (the default): what it is,
 *  what turning it on does, and the one deliberate button. */
export function CrunchyrollSetupCard({ view }: { view: CrunchyrollView }) {
  const { t } = useTranslation('integrations');
  const { turnOn, pending } = useHouseholdSwitch(view);
  return (
    <SectionCard title={t('crunchyroll.title')}>
      <Alert severity="info">{t('crunchyroll.setup.off')}</Alert>
      <Typography>{t('crunchyroll.setup.what')}</Typography>
      <Box component="ul" sx={{ m: 0, pl: 3, '& li': { mb: 0.5 } }}>
        <li>{t('crunchyroll.setup.effect_people')}</li>
        <li>{t('crunchyroll.setup.effect_others')}</li>
        <li>{t('crunchyroll.setup.effect_devices')}</li>
        <li>{t('crunchyroll.setup.effect_rules')}</li>
      </Box>
      {view.series.length > 0 && (
        <Hint>{t('crunchyroll.setup.kept', { count: view.series.length })}</Hint>
      )}
      <Box>
        <Button variant="contained" disabled={pending} onClick={() => void turnOn()}>
          {t('crunchyroll.setup.turn_on')}
        </Button>
      </Box>
    </SectionCard>
  );
}

/** The page's first card while the integration is on. */
export function CrunchyrollOnCard({ view }: { view: CrunchyrollView }) {
  const { t } = useTranslation('integrations');
  const { turnOff, pending } = useHouseholdSwitch(view);
  return (
    <SectionCard
      title={t('crunchyroll.title')}
      actions={
        <Button color="error" disabled={pending} onClick={() => void turnOff()}>
          {t('crunchyroll.switch.off.button')}
        </Button>
      }
    >
      <div>
        <StatusChip tone="allowed" label={t('crunchyroll.on')} />
      </div>
      <Hint>{t('crunchyroll.intro')}</Hint>
    </SectionCard>
  );
}

/** Who the integration manages. A person it is off for is not restricted
 *  by it at all, which the popup spells out. */
export function CrunchyrollPeopleCard({ people }: { people: CrunchyrollPerson[] }) {
  const { t } = useTranslation(['integrations', 'common']);
  const confirm = useConfirm();
  const save = useActionMutation({
    mutationFn: crunchyrollApi.setPerson,
    invalidate: INVALIDATE,
  });

  const toggle = async (p: CrunchyrollPerson, enabled: boolean) => {
    const name = p.display_name;
    const points = enabled
      ? [
          p.shows > 0
            ? t('crunchyroll.person.on.approved', { name, count: p.shows })
            : t('crunchyroll.person.on.nothing_approved', { name }),
          t('crunchyroll.person.on.not_signed_out'),
          ...(p.devices_blocked.length > 0
            ? [
                t('crunchyroll.person.on.blocked', {
                  count: p.devices_blocked.length,
                  names: p.devices_blocked.join(', '),
                }),
              ]
            : []),
        ]
      : [
          t('crunchyroll.person.off.unrestricted', { name }),
          t('crunchyroll.person.off.not_signed_out'),
          t('crunchyroll.person.off.still_decrypted', { count: p.devices_decrypted.length }),
          t('crunchyroll.person.off.kept', { count: p.shows }),
        ];
    const ok = await confirm({
      title: t(enabled ? 'crunchyroll.person.on.title' : 'crunchyroll.person.off.title', { name }),
      body: t(enabled ? 'crunchyroll.person.on.body' : 'crunchyroll.person.off.body', { name }),
      points,
      confirmLabel: t('common:confirm.agree'),
      destructive: !enabled,
    });
    if (ok) save.mutate({ userId: p.id, enabled });
  };

  const columns: Column<CrunchyrollPerson>[] = [
    {
      id: 'name',
      header: t('crunchyroll.people.person'),
      cell: (p) => p.display_name,
      sortKind: 'text',
      sortValue: (p) => p.display_name,
    },
    {
      id: 'enabled',
      header: t('crunchyroll.people.managed'),
      cell: (p) => (
        <Switch
          checked={p.enabled}
          disabled={save.isPending}
          onChange={(e) => void toggle(p, e.target.checked)}
          slotProps={{
            input: { 'aria-label': t('crunchyroll.people.managed_for', { name: p.display_name }) },
          }}
        />
      ),
    },
    {
      id: 'effect',
      header: t('crunchyroll.people.effect'),
      cell: (p) => {
        if (!p.enabled) return <Hint component="span">{t('crunchyroll.people.not_managed')}</Hint>;
        if (p.shows === 0)
          return <Hint component="span">{t('crunchyroll.people.nothing_approved')}</Hint>;
        return t('crunchyroll.people.shows', { count: p.shows });
      },
    },
    devicesColumn(
      t('crunchyroll.people.devices'),
      (p) => ({
        enabled: p.enabled,
        ready: p.devices_decrypted.length,
        blocked: p.devices_blocked,
      }),
      (devices) => t('crunchyroll.people.blocked_devices', { devices }),
    ),
  ];
  return (
    <SectionCard title={t('crunchyroll.people.title')}>
      <Hint>{t('crunchyroll.people.hint')}</Hint>
      <DataTable
        tableId="crunchyrollPeopleTable"
        ariaLabel={t('crunchyroll.people.title')}
        columns={columns}
        rows={people}
        getRowId={(p) => p.id}
        emptyText={t('crunchyroll.people.empty')}
      />
    </SectionCard>
  );
}

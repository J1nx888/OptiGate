import Button from '@mui/material/Button';
import Checkbox from '@mui/material/Checkbox';
import Dialog from '@mui/material/Dialog';
import DialogActions from '@mui/material/DialogActions';
import DialogContent from '@mui/material/DialogContent';
import DialogTitle from '@mui/material/DialogTitle';
import Stack from '@mui/material/Stack';
import Switch from '@mui/material/Switch';
import TextField from '@mui/material/TextField';
import Typography from '@mui/material/Typography';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import { type YouTubePerson, youtubeApi, youtubeKeys } from '@/api/endpoints/youtube';
import { type Column, DataTable } from '@/components/DataTable';
import { Hint, SectionCard } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';

import { devicesColumn } from '../devicesColumn';

/** Who the integration is switched on for. A person who isn't switched on
 *  is not affected at all. A switched-on person's devices that aren't
 *  bump-enabled get YouTube blocked and can't use the Watch page, so each
 *  row says how many of their devices will work and names the ones that
 *  won't. */
export function PeopleCard({ people }: { people: YouTubePerson[] }) {
  const { t } = useTranslation(['integrations', 'common']);
  const confirm = useConfirm();
  const save = useActionMutation({
    mutationFn: youtubeApi.savePerson,
    invalidate: [youtubeKeys.view],
  });
  // "More today": extra live searches for one person, for today only.
  const [granting, setGranting] = useState<YouTubePerson | null>(null);
  const [extra, setExtra] = useState('');
  const grant = useActionMutation({
    mutationFn: youtubeApi.addSearchBonus,
    invalidate: [youtubeKeys.view],
    onSuccess: () => {
      setGranting(null);
    },
  });
  const extraNumber = Number(extra);
  const extraValid = Number.isInteger(extraNumber) && extraNumber >= 1 && extraNumber <= 100;
  const update = (p: YouTubePerson, patch: Partial<YouTubePerson>) => {
    const next = { ...p, ...patch };
    save.mutate({
      userId: p.id,
      enabled: next.enabled,
      include_shorts: next.include_shorts,
      search_enabled: next.search_enabled,
      search_daily_limit: next.search_daily_limit,
    });
  };
  // Every change of a person's switch is agreed to first (internal #172), with
  // what it means for that person and their devices.
  const toggle = async (p: YouTubePerson, enabled: boolean) => {
    const name = p.display_name;
    const ready = p.devices.filter((d) => d.bump_eligible).length;
    const devices =
      ready > 0
        ? t('youtube.people.switch.on_ready', { count: ready })
        : p.devices.length === 0
          ? t('youtube.people.confirm_no_devices', { name })
          : t('youtube.people.confirm_none_ready', { name, count: p.devices.length });
    const ok = await confirm({
      title: t(enabled ? 'youtube.people.switch.on_title' : 'youtube.people.switch.off_title', {
        name,
      }),
      body: t('youtube.people.switch.body', { name }),
      points: enabled
        ? [
            t('youtube.people.switch.on_blocked', { name }),
            devices,
            t('youtube.people.switch.on_not_signed_out'),
          ]
        : [
            t('youtube.people.switch.off_unrestricted', { name }),
            t('youtube.people.switch.off_not_signed_out'),
            t('youtube.people.switch.off_watch_page'),
          ],
      confirmLabel: t('common:confirm.agree'),
      destructive: !enabled,
    });
    if (ok) update(p, { enabled });
  };
  const columns: Column<YouTubePerson>[] = [
    {
      id: 'name',
      header: t('youtube.people.person'),
      cell: (p) => p.display_name,
      sortKind: 'text',
      sortValue: (p) => p.display_name,
    },
    {
      id: 'enabled',
      header: t('youtube.people.enabled'),
      cell: (p) => (
        <Switch
          checked={p.enabled}
          disabled={save.isPending}
          slotProps={{
            input: { 'aria-label': t('youtube.people.enabled_for', { name: p.display_name }) },
          }}
          onChange={(e) => {
            void toggle(p, e.target.checked);
          }}
        />
      ),
    },
    {
      id: 'shorts',
      header: t('youtube.people.shorts'),
      cell: (p) => (
        <Checkbox
          checked={p.include_shorts}
          disabled={!p.enabled || save.isPending}
          slotProps={{
            input: { 'aria-label': t('youtube.people.shorts_for', { name: p.display_name }) },
          }}
          onChange={(e) => {
            update(p, { include_shorts: e.target.checked });
          }}
        />
      ),
    },
    {
      id: 'search',
      header: t('youtube.people.search'),
      cell: (p) => (
        <Stack direction="row" spacing={1} sx={{ alignItems: 'center' }}>
          <Checkbox
            checked={p.search_enabled}
            disabled={!p.enabled || save.isPending}
            slotProps={{
              input: { 'aria-label': t('youtube.people.search_for', { name: p.display_name }) },
            }}
            onChange={(e) => {
              update(p, { search_enabled: e.target.checked });
            }}
          />
          <TextField
            type="number"
            size="small"
            disabled={!p.enabled || !p.search_enabled || save.isPending}
            label={t('youtube.people.per_day')}
            defaultValue={p.search_daily_limit}
            slotProps={{ htmlInput: { min: 0, max: 100 } }}
            sx={{ width: 100 }}
            onBlur={(e) => {
              const value = Number(e.target.value);
              if (Number.isInteger(value) && value !== p.search_daily_limit)
                update(p, { search_daily_limit: value });
            }}
          />
          <Stack spacing={0}>
            <Typography variant="caption">
              {t('youtube.people.used_today', {
                used: p.searches_today,
                limit: p.search_daily_limit + p.search_bonus_today,
              })}
            </Typography>
            {p.search_bonus_today > 0 && (
              <Typography variant="caption" color="text.secondary">
                {t('youtube.people.bonus_today', { count: p.search_bonus_today })}
              </Typography>
            )}
          </Stack>
          <Button
            size="small"
            disabled={!p.enabled || !p.search_enabled}
            aria-label={t('youtube.people.more_for', { name: p.display_name })}
            onClick={() => {
              setExtra(String(Math.max(1, p.search_daily_limit)));
              setGranting(p);
            }}
          >
            {t('youtube.people.more')}
          </Button>
        </Stack>
      ),
    },
    devicesColumn(
      t('youtube.people.devices'),
      (p) => ({
        enabled: p.enabled,
        ready: p.devices.filter((d) => d.bump_eligible).length,
        blocked: p.devices.filter((d) => !d.bump_eligible).map((d) => d.label),
      }),
      (devices) => t('youtube.people.blocked_devices', { devices }),
    ),
  ];
  return (
    <SectionCard title={t('youtube.people.title')}>
      <Hint>{t('youtube.people.hint')}</Hint>
      <DataTable
        tableId="youtube-people"
        ariaLabel={t('youtube.people.title')}
        columns={columns}
        rows={people}
        getRowId={(p) => p.id}
        emptyText={t('youtube.people.empty')}
      />
      <Dialog
        open={granting !== null}
        onClose={() => {
          setGranting(null);
        }}
        aria-labelledby="youtube-more-title"
      >
        <DialogTitle id="youtube-more-title">
          {t('youtube.people.more_title', { name: granting?.display_name ?? '' })}
        </DialogTitle>
        <DialogContent>
          <Hint>
            {t('youtube.people.more_body', {
              used: granting?.searches_today ?? 0,
              limit: (granting?.search_daily_limit ?? 0) + (granting?.search_bonus_today ?? 0),
            })}
          </Hint>
          <TextField
            type="number"
            size="small"
            label={t('youtube.people.more_count')}
            value={extra}
            error={!extraValid}
            helperText={!extraValid ? t('youtube.people.more_range') : ' '}
            slotProps={{ htmlInput: { min: 1, max: 100 } }}
            onChange={(e) => {
              setExtra(e.target.value);
            }}
            sx={{ mt: 2, width: 160 }}
          />
        </DialogContent>
        <DialogActions>
          <Button
            onClick={() => {
              setGranting(null);
            }}
          >
            {t('youtube.approved.cancel')}
          </Button>
          <Button
            variant="contained"
            disabled={!extraValid || grant.isPending}
            onClick={() => {
              if (granting) grant.mutate({ userId: granting.id, extra: extraNumber });
            }}
          >
            {t('youtube.people.more_confirm')}
          </Button>
        </DialogActions>
      </Dialog>
    </SectionCard>
  );
}

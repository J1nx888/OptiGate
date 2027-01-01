import Alert from '@mui/material/Alert';
import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import MenuItem from '@mui/material/MenuItem';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import Typography from '@mui/material/Typography';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import {
  AWAY_INVALIDATE,
  awayApi,
  type ManagedLimits,
  SETUP_GUIDE_FIX,
  type TimeRequest,
  UNLIMITED,
} from '@/api/endpoints/awayFromHome';
import { AppLink } from '@/components/AppLink';
import { Hint } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useStateWhile } from '@/hooks/useStateWhile';

import { DayFields } from './DayFields';
import { GrantChoices } from './GrantChoices';
import { asText, parseMinutes } from './limitMinutes';
import { TodaysAnswers } from './TodaysAnswers';

/** The whole phone, in the "Add time for" choice. Not empty: a select shows
 *  an empty value as nothing chosen. No Android package lacks a dot. */
const WHOLE_PHONE = 'whole-phone';

interface AppRow {
  package: string;
  label: string;
  minutes: string;
}

function Requests({
  deviceId,
  person,
  requests,
}: {
  deviceId: number;
  person: string;
  requests: TimeRequest[];
}) {
  const { t } = useTranslation('away');
  const answer = useActionMutation({
    mutationFn: awayApi.answerTimeRequest,
    invalidate: AWAY_INVALIDATE,
  });

  return (
    <Stack spacing={1}>
      {requests.map((request) => (
        <Alert key={request.id} severity="info">
          <Stack spacing={1}>
            <span>
              {t('limits.asks', {
                name: person,
                what: request.label ?? t('limits.whole_phone'),
              })}
            </span>
            <Stack
              direction="row"
              useFlexGap
              sx={{ flexWrap: 'wrap', gap: 1, alignItems: 'center' }}
            >
              <GrantChoices
                primary
                name={request.label ?? t('limits.whole_phone_name')}
                busy={answer.isPending}
                label={(minutes) => t('limits.grant', { minutes })}
                onGrant={(minutes) => {
                  answer.mutate({ deviceId, requestId: request.id, minutes });
                }}
              />
              <Button
                size="small"
                disabled={answer.isPending}
                onClick={() => {
                  answer.mutate({ deviceId, requestId: request.id, minutes: null });
                }}
              >
                {t('limits.decline')}
              </Button>
            </Stack>
          </Stack>
        </Alert>
      ))}
    </Stack>
  );
}

function AddTime({ deviceId, limits }: { deviceId: number; limits: ManagedLimits }) {
  const { t } = useTranslation('away');
  const [target, setTarget] = useState(WHOLE_PHONE);
  const add = useActionMutation({ mutationFn: awayApi.addTime, invalidate: AWAY_INVALIDATE });

  return (
    <Stack spacing={1}>
      <Typography variant="subtitle2" component="h4">
        {t('limits.add_title')}
      </Typography>
      <Stack
        direction={{ xs: 'column', sm: 'row' }}
        spacing={1}
        sx={{ alignItems: { sm: 'center' } }}
      >
        <TextField
          select
          size="small"
          label={t('limits.add_for')}
          value={target}
          onChange={(e) => {
            setTarget(e.target.value);
          }}
          sx={{ minWidth: 200 }}
        >
          <MenuItem value={WHOLE_PHONE}>{t('limits.whole_phone')}</MenuItem>
          {limits.apps.map((app) => (
            <MenuItem key={app.package} value={app.package}>
              {app.label}
            </MenuItem>
          ))}
        </TextField>
        <GrantChoices
          name={t('limits.add_title')}
          busy={add.isPending}
          label={(minutes) => t('limits.add', { minutes })}
          onGrant={(minutes) => {
            add.mutate({ deviceId, pkg: target === WHOLE_PHONE ? null : target, minutes });
          }}
        />
      </Stack>
    </Stack>
  );
}

function LimitsForm({ deviceId, limits }: { deviceId: number; limits: ManagedLimits }) {
  const { t } = useTranslation('away');
  const savedRows: AppRow[] = limits.apps.map((app) => ({
    package: app.package,
    label: app.label,
    minutes: String(app.minutes),
  }));
  const savedDays = limits.days.map(asText);
  // The days and the apps each start again when another parent changes them.
  const [days, setDays] = useStateWhile(JSON.stringify(savedDays), savedDays);
  const [rows, setRows] = useStateWhile(JSON.stringify(savedRows), savedRows);
  const save = useActionMutation({
    mutationFn: awayApi.changeLimits,
    invalidate: AWAY_INVALIDATE,
  });

  const parsedDays = days.map(parseMinutes);
  const parsedApps = rows.map((row) => parseMinutes(row.minutes));
  const valid =
    parsedDays.every((m) => m !== undefined) &&
    parsedApps.every((m) => m !== undefined && m !== null);
  const daysChanged = days.some((text, weekday) => text !== savedDays[weekday]);
  const changedApps = [
    ...rows
      .map((row, i) => ({ package: row.package, minutes: parsedApps[i] ?? 0, text: row.minutes }))
      .filter((app) => app.text !== savedRows.find((r) => r.package === app.package)?.minutes)
      .map(({ package: pkg, minutes }) => ({ package: pkg, minutes })),
    ...savedRows
      .filter((row) => !rows.some((r) => r.package === row.package))
      .map((row) => ({ package: row.package, minutes: null })),
  ];
  const changed = daysChanged || changedApps.length > 0;
  const unlimited = limits.known.filter((app) => !rows.some((row) => row.package === app.package));
  const today = new Map(limits.apps.map((app) => [app.package, app]));
  // "8 used today, +15 extra": what a parent gave shows next to the app (internal #456).
  const usageText = (pkg: string) => {
    const app = today.get(pkg);
    if (!app) return null;
    const used = t('limits.app_used', { used: app.used });
    if (app.extra >= UNLIMITED) return `${used}, ${t('limits.app_unlimited')}`;
    if (app.extra > 0) return `${used}, ${t('limits.app_extra', { extra: app.extra })}`;
    return used;
  };

  return (
    <Stack spacing={1.5}>
      <Typography variant="subtitle2" component="h4">
        {t('limits.days_title')}
      </Typography>
      <DayFields days={days} onChange={setDays} />

      <Typography variant="subtitle2" component="h4">
        {t('limits.apps_title')}
      </Typography>
      {rows.map((row, index) => (
        <Stack key={row.package} direction="row" spacing={1} sx={{ alignItems: 'center' }}>
          <Box sx={{ minWidth: 160 }}>
            <span>{row.label}</span>
            {today.has(row.package) && (
              <Typography variant="caption" color="text.secondary" component="div">
                {usageText(row.package)}
              </Typography>
            )}
          </Box>
          <TextField
            size="small"
            label={t('limits.minutes')}
            value={row.minutes}
            error={parsedApps[index] === undefined || parsedApps[index] === null}
            onChange={(e) => {
              setRows(rows.map((r, i) => (i === index ? { ...r, minutes: e.target.value } : r)));
            }}
            slotProps={{
              htmlInput: {
                inputMode: 'numeric',
                'aria-label': `${row.label} ${t('limits.minutes')}`,
              },
            }}
            sx={{ width: 120 }}
          />
          <Button
            aria-label={t('limits.remove_app', { app: row.label })}
            onClick={() => {
              setRows(rows.filter((_r, i) => i !== index));
            }}
          >
            {t('limits.remove')}
          </Button>
        </Stack>
      ))}
      {unlimited.length > 0 && (
        <TextField
          select
          size="small"
          label={t('limits.add_app')}
          value=""
          onChange={(e) => {
            const app = unlimited.find((a) => a.package === e.target.value);
            if (app) setRows([...rows, { package: app.package, label: app.label, minutes: '' }]);
          }}
          sx={{ maxWidth: 280 }}
        >
          {unlimited.map((app) => (
            <MenuItem key={app.package} value={app.package}>
              {app.label}
            </MenuItem>
          ))}
        </TextField>
      )}

      <Box>
        <Button
          variant="contained"
          disabled={save.isPending || !valid || !changed}
          onClick={() => {
            save.mutate({
              deviceId,
              ...(daysChanged && { days: parsedDays.map((m) => m ?? null) }),
              ...(changedApps.length > 0 && { apps: changedApps }),
            });
          }}
        >
          {t('limits.save')}
        </Button>
      </Box>
    </Stack>
  );
}

/** Daily and per-app limits on the device page's Manage card (internal #214
 *  Phase 2 slice 5): today's use, the child's requests for more time,
 *  adding time unasked, and the limits themselves. All of it works from
 *  away, since a request reaches a parent anywhere. */
export function LimitsSection({
  deviceId,
  person,
  limits,
}: {
  deviceId: number;
  person: string;
  limits: ManagedLimits;
}) {
  const { t } = useTranslation('away');
  const today = limits.today;

  return (
    <Stack spacing={1.5}>
      <Typography variant="subtitle1" component="h3">
        {t('limits.title', { name: person })}
      </Typography>
      <Hint>{t('limits.hint', { name: person })}</Hint>
      {limits.usage_access === false && (
        <Alert severity="warning">
          {t('limits.usage_off')} <AppLink to={SETUP_GUIDE_FIX}>{t('kit.how_to_fix')}</AppLink>
        </Alert>
      )}
      <Typography>
        {today.minutes === null
          ? t('limits.today_none', { used: today.used })
          : t('limits.today_limit', { used: today.used, minutes: today.minutes })}
      </Typography>
      {today.extra > 0 && (
        <Hint>
          {today.extra >= UNLIMITED
            ? t('limits.today_unlimited')
            : t('limits.today_extra', { extra: today.extra })}
        </Hint>
      )}
      <Requests deviceId={deviceId} person={person} requests={limits.requests} />
      <TodaysAnswers deviceId={deviceId} answers={limits.answers} />
      <AddTime deviceId={deviceId} limits={limits} />
      <LimitsForm deviceId={deviceId} limits={limits} />
    </Stack>
  );
}

import Button from '@mui/material/Button';
import MenuItem from '@mui/material/MenuItem';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import Typography from '@mui/material/Typography';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import { UNLIMITED } from '@/api/endpoints/awayFromHome';
import { useStateWhile } from '@/hooks/useStateWhile';
import { asText, parseMinutes } from '@/pages/devices/limitMinutes';
import { useDurationText } from '@/pages/home/useDurationText';
import { ListRow } from '@/components/rows/ListRow';

import { type PhoneApp, RULE } from './phoneApps';

export type AppChoice =
  | { rule: typeof RULE.allowed }
  | { rule: typeof RULE.minutes; minutes: number }
  | { rule: typeof RULE.notAllowed };

/** In the choice: asks how many minutes. */
const ASK_MINUTES = 'ask-minutes';

const MINUTES_IN_HOUR = 60;

/** One app: its name, its use today, and what a parent chose for it. */
export function PhoneAppRow({
  app,
  approvals,
  counted,
  busy,
  onChoose,
}: {
  app: PhoneApp;
  /** Install approvals are on, so an app can be turned down. */
  approvals: boolean;
  /** The phone counts the time its apps are open. */
  counted: boolean;
  busy: boolean;
  onChoose: (choice: AppChoice) => unknown;
}) {
  const { t } = useTranslation('users');
  const [asking, setAsking] = useState(false);
  const says = useAppText(app, counted);
  const limitText = useLimitText();
  const name = app.sharesName ? `${app.label} (${app.package})` : app.label;
  // The box takes a limit only for an app on the phone, or one that has a limit.
  const canLimit = app.on_phone || app.limit !== null;

  const control =
    app.rule === RULE.always ? (
      <Typography variant="body2">{t('apps.rule.always')}</Typography>
    ) : (
      <TextField
        select
        size="small"
        value={app.rule}
        disabled={busy}
        onChange={(e) => {
          const picked = e.target.value;
          setAsking(picked === ASK_MINUTES);
          if (picked === RULE.allowed || picked === RULE.notAllowed) onChoose({ rule: picked });
        }}
        slotProps={{ select: { SelectDisplayProps: { 'aria-label': name } } }}
        sx={{ minWidth: 170 }}
      >
        {app.rule === RULE.waiting && (
          <MenuItem value={RULE.waiting} disabled>
            {t('apps.rule.waiting')}
          </MenuItem>
        )}
        <MenuItem value={RULE.allowed}>{t('apps.rule.allowed')}</MenuItem>
        {app.rule === RULE.minutes && app.limit && (
          <MenuItem value={RULE.minutes}>{limitText(app.limit.minutes)}</MenuItem>
        )}
        {canLimit && (
          <MenuItem value={ASK_MINUTES}>
            {t(app.rule === RULE.minutes ? 'apps.rule.other_minutes' : 'apps.rule.some_minutes')}
          </MenuItem>
        )}
        {approvals && <MenuItem value={RULE.notAllowed}>{t('apps.rule.not_allowed')}</MenuItem>}
      </TextField>
    );

  return (
    <ListRow
      hint={says}
      actions={control}
      below={
        asking && (
          <MinutesForm
            name={name}
            minutes={app.limit?.minutes ?? null}
            busy={busy}
            onSave={(minutes) => {
              setAsking(false);
              onChoose({ rule: RULE.minutes, minutes });
            }}
            onCancel={() => {
              setAsking(false);
            }}
          />
        )
      }
    >
      {app.label}
    </ListRow>
  );
}

function MinutesForm({
  name,
  minutes,
  busy,
  onSave,
  onCancel,
}: {
  name: string;
  minutes: number | null;
  busy: boolean;
  onSave: (minutes: number) => void;
  onCancel: () => void;
}) {
  const { t } = useTranslation(['users', 'common']);
  const [text, setText] = useStateWhile(String(minutes), asText(minutes));
  const chosen = parseMinutes(text);
  const usable = chosen !== null && chosen !== undefined;
  return (
    <Stack
      component="form"
      direction="row"
      useFlexGap
      aria-label={t('apps.minutes_for', { app: name })}
      onSubmit={(e) => {
        e.preventDefault();
        if (usable) onSave(chosen);
      }}
      sx={{ gap: 1, flexWrap: 'wrap', alignItems: 'center', py: 1 }}
    >
      <TextField
        size="small"
        label={t('apps.minutes')}
        value={text}
        error={chosen === undefined}
        onChange={(e) => {
          setText(e.target.value);
        }}
        slotProps={{ htmlInput: { inputMode: 'numeric' } }}
        sx={{ width: 150 }}
      />
      <Button type="submit" variant="contained" size="small" disabled={busy || !usable}>
        {t('common:actions.save')}
      </Button>
      <Button size="small" onClick={onCancel}>
        {t('common:actions.cancel')}
      </Button>
    </Stack>
  );
}

/** "1 hour a day", "45 min a day". */
function useLimitText() {
  const { t } = useTranslation('users');
  const duration = useDurationText();
  return (minutes: number) =>
    minutes > 0 && minutes % MINUTES_IN_HOUR === 0
      ? t('apps.rule.hours', { count: minutes / MINUTES_IN_HOUR })
      : t('apps.rule.minutes', { time: duration(minutes) });
}

/** What the row says under the app's name. */
function useAppText(app: PhoneApp, counted: boolean): string {
  const { t } = useTranslation(['users', 'away']);
  const duration = useDurationText();
  const today = () => {
    if (app.rule === RULE.always) return t('apps.not_counted');
    if (!counted || app.used === null) return null;
    return app.used > 0 ? t('apps.used', { time: duration(app.used) }) : t('apps.none_counted');
  };
  const extra = () => {
    if (app.rule !== RULE.minutes || !app.limit || app.limit.extra === 0) return null;
    return app.limit.extra >= UNLIMITED
      ? t('away:limits.app_unlimited')
      : t('away:limits.app_extra', { extra: duration(app.limit.extra) });
  };
  return [
    app.sharesName && app.package,
    !app.on_phone && t('away:apps.not_on_phone'),
    app.rule === RULE.waiting && app.preloaded && t('away:apps.preloaded'),
    app.on_phone && today(),
    extra(),
    app.turnedDownBefore && t('apps.turned_down_before'),
  ]
    .filter(Boolean)
    .join(', ');
}

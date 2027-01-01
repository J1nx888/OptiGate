import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import { GRANTS, MAX_MINUTES, UNLIMITED } from '@/api/endpoints/awayFromHome';

/** Whole minutes from 1 to a day, or undefined. */
const parseGrant = (text: string): number | undefined => {
  const minutes = Number(text);
  return text.trim() !== '' && Number.isInteger(minutes) && minutes >= 1 && minutes <= MAX_MINUTES
    ? minutes
    : undefined;
};

/** The extra time a parent can give (internal #454): the quick choices, no limit
 *  for the rest of today, or any number of minutes they type. `label` words
 *  a quick choice ("15 min", "Add 15 min"); `name` says what the time is
 *  for, to tell several of these on a page apart. */
export function GrantChoices({
  label,
  name,
  busy,
  primary = false,
  onGrant,
}: {
  label: (minutes: number) => string;
  name: string;
  busy: boolean;
  primary?: boolean;
  onGrant: (minutes: number) => void;
}) {
  const { t } = useTranslation('away');
  const [custom, setCustom] = useState<string | null>(null);
  const variant = primary ? 'contained' : 'text';
  const minutes = custom === null ? undefined : parseGrant(custom);

  return (
    <Stack
      role="group"
      aria-label={name}
      direction="row"
      useFlexGap
      sx={{ flexWrap: 'wrap', gap: 1, alignItems: 'center' }}
    >
      {GRANTS.map((choice) => (
        <Button
          key={choice}
          size="small"
          variant={variant}
          disabled={busy}
          onClick={() => {
            onGrant(choice);
          }}
        >
          {label(choice)}
        </Button>
      ))}
      <Button
        size="small"
        variant={variant}
        disabled={busy}
        onClick={() => {
          onGrant(UNLIMITED);
        }}
      >
        {t('limits.unlimited')}
      </Button>
      {custom === null ? (
        <Button
          size="small"
          disabled={busy}
          onClick={() => {
            setCustom('');
          }}
        >
          {t('limits.custom')}
        </Button>
      ) : (
        <Stack direction="row" spacing={1} sx={{ alignItems: 'center' }}>
          <TextField
            size="small"
            label={t('limits.minutes')}
            value={custom}
            error={custom !== '' && minutes === undefined}
            onChange={(e) => {
              setCustom(e.target.value);
            }}
            slotProps={{
              htmlInput: {
                inputMode: 'numeric',
                'aria-label': t('limits.custom_aria', { what: name }),
              },
            }}
            sx={{ width: 110 }}
          />
          <Button
            size="small"
            variant="contained"
            disabled={busy || minutes === undefined}
            onClick={() => {
              if (minutes === undefined) return;
              onGrant(minutes);
              setCustom(null);
            }}
          >
            {t('limits.custom_give')}
          </Button>
        </Stack>
      )}
    </Stack>
  );
}

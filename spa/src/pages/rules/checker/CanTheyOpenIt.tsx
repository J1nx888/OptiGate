import Alert from '@mui/material/Alert';
import Button from '@mui/material/Button';
import CircularProgress from '@mui/material/CircularProgress';
import MenuItem from '@mui/material/MenuItem';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import { useEntityLookups } from '@/api/endpoints/lookups';
import { type SiteCheckInput, useFiltersSavedAt, useSiteCheck } from '@/api/endpoints/siteCheck';
import { ApiError } from '@/api/errors';
import { SectionCard } from '@/components/SectionCard';
import { useServerText } from '@/i18n/useServerText';

import { CheckAnswers } from './CheckAnswers';

interface Check {
  input: SiteCheckInput;
  attempt: number;
  /** When the filters it was asked under were saved. */
  filtersSavedAt: number;
}

/** Pick a child, type a site: whether it opens for them now, and why. */
export function CanTheyOpenIt() {
  const { t } = useTranslation('rules');
  const people = useEntityLookups().data?.users ?? [];
  const [picked, setPicked] = useState<number | null>(null);
  const [site, setSite] = useState('');
  const [missing, setMissing] = useState(false);
  const [check, setCheck] = useState<Check | null>(null);
  const filtersSavedAt = useFiltersSavedAt();
  const user = picked ?? people[0]?.id ?? null;
  if (user === null) return null;

  const ask = () => {
    const input = { user, site: site.trim() };
    setMissing(input.site === '');
    if (input.site === '') return;
    setCheck((last) => ({ input, attempt: (last?.attempt ?? 0) + 1, filtersSavedAt }));
  };

  return (
    <SectionCard title={t('check.title')}>
      <Stack
        component="form"
        noValidate
        aria-label={t('check.title')}
        direction={{ xs: 'column', sm: 'row' }}
        spacing={1}
        sx={{ alignItems: { sm: 'flex-start' } }}
        onSubmit={(e) => {
          e.preventDefault();
          ask();
        }}
      >
        <TextField
          select
          size="small"
          label={t('check.who')}
          value={user}
          onChange={(e) => {
            setPicked(Number(e.target.value));
            setCheck(null);
          }}
          sx={{ minWidth: 160 }}
        >
          {people.map((person) => (
            <MenuItem key={person.id} value={person.id}>
              {person.label}
            </MenuItem>
          ))}
        </TextField>
        <TextField
          size="small"
          label={t('check.site')}
          placeholder={t('check.site_placeholder')}
          value={site}
          error={missing}
          helperText={missing && t('check.site_missing')}
          onChange={(e) => {
            setSite(e.target.value);
            setCheck(null);
          }}
          sx={{ flex: 1 }}
        />
        <Button type="submit" variant="contained">
          {t('check.submit')}
        </Button>
      </Stack>
      {check?.filtersSavedAt === filtersSavedAt && <CheckResult check={check} />}
    </SectionCard>
  );
}

function CheckResult({ check }: { check: Check }) {
  const { t } = useTranslation('rules');
  const serverText = useServerText();
  const query = useSiteCheck(check.input, check.attempt);
  if (query.isPending) return <CircularProgress size={24} aria-label={t('check.checking')} />;
  if (query.isError) {
    return <Alert severity="error">{serverText(ApiError.from(query.error))}</Alert>;
  }
  return <CheckAnswers check={query.data} />;
}

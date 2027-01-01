import Button from '@mui/material/Button';
import Collapse from '@mui/material/Collapse';
import MenuItem from '@mui/material/MenuItem';
import Stack from '@mui/material/Stack';
import { useState } from 'react';
import { useForm } from 'react-hook-form';
import { useTranslation } from 'react-i18next';
import { Link as RouterLink, useNavigate } from 'react-router';

import {
  type DayType,
  type Holiday,
  holidaysApi,
  type HolidaysResponse,
  useHolidaysQuery,
} from '@/api/endpoints/holidays';
import { AddToggle } from '@/components/AddToggle';
import { AppLink } from '@/components/AppLink';
import { EMPTY_ACCESS } from '@/components/accessSelection';
import { StatusChip } from '@/components/badges';
import { type Column, DataTable } from '@/components/DataTable';
import { RhfTextField } from '@/components/form/RhfTextField';
import { QueryState } from '@/components/QueryState';
import { Hint } from '@/components/SectionCard';
import { formatDay, formatDayOfYear } from '@/datetime/format';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useServerFieldErrors } from '@/hooks/useServerFieldErrors';
import { RuleFold } from '@/pages/rules/RuleFold';
import { holidayHref } from '@/schedules/links';

import { DAY_TYPES, nextStart, shownDates, useHolidayLabels } from './holidayLabels';
import { HOLIDAY_INVALIDATE } from './shared';

/** The Schedules tab's Holidays (internal #276): every holiday, what it behaves
 *  like, who it is for and its current or next dates. */
export function HolidaysCard() {
  const { t } = useTranslation('schedules');
  const query = useHolidaysQuery();
  return (
    <RuleFold
      section="holidays"
      title={t('holidays.title')}
      summary={query.data && <HolidaysSummary data={query.data} />}
    >
      <QueryState query={query}>{(data) => <HolidayList data={data} />}</QueryState>
    </RuleFold>
  );
}

/** The holiday that is on or comes next: "Next: Winter break, Dec 23 to Jan 3". */
function HolidaysSummary({ data }: { data: HolidaysResponse }) {
  const { t } = useTranslation('schedules');
  const labels = useHolidayLabels();
  const [next] = data.items
    .flatMap((holiday) => {
      const dates = shownDates(holiday, data.today);
      return dates ? [{ name: holiday.name, dates }] : [];
    })
    .sort(
      (a, b) =>
        Number(b.dates.status === 'current') - Number(a.dates.status === 'current') ||
        nextStart(a.dates, data.today).localeCompare(nextStart(b.dates, data.today)),
    );
  if (!next) return <>{data.items.length ? t('holidays.dates_none') : t('holidays.empty')}</>;
  return next.dates.status === 'current' ? (
    <>{t('holidays.summary_now', { name: next.name })}</>
  ) : (
    <>{t('holidays.summary_next', { name: next.name, range: labels.range(next.dates) })}</>
  );
}

function HolidayList({ data }: { data: HolidaysResponse }) {
  const { t } = useTranslation('schedules');
  const [adding, setAdding] = useState(false);
  const labels = useHolidayLabels();
  const columns: Column<Holiday>[] = [
    {
      id: 'name',
      header: t('holidays.columns.name'),
      cell: (h) => <AppLink to={holidayHref(h.id)}>{h.name}</AppLink>,
      sortKind: 'text',
      sortValue: (h) => h.name,
    },
    {
      id: 'behaves',
      header: t('holidays.columns.behaves'),
      cell: (h) => t(`holidays.like.${h.day_type}`),
    },
    {
      id: 'for',
      header: t('holidays.columns.for'),
      cell: (h) => labels.forLabel(h),
    },
    {
      id: 'dates',
      header: t('holidays.columns.dates'),
      cell: (h) => <DatesCell holiday={h} today={data.today} />,
      sortKind: 'text',
      sortValue: (h) => {
        const shown = shownDates(h, data.today);
        return shown ? nextStart(shown, data.today) : undefined;
      },
    },
  ];
  return (
    <>
      <Hint>{t('holidays.hint')}</Hint>
      <div>
        <AddToggle label={t('holidays.add')} adding={adding} variant="text" onChange={setAdding} />
      </div>
      <Collapse in={adding} unmountOnExit>
        <AddHolidayForm />
      </Collapse>
      <DataTable
        tableId="holidaysTable"
        ariaLabel={t('holidays.aria')}
        columns={columns}
        rows={data.items}
        getRowId={(h) => h.id}
        emptyText={t('holidays.empty')}
      />
    </>
  );
}

/** "Today", "Until Jan 1, 2027" or "Next: Dec 21, 2026 to Jan 1, 2027",
 *  with its chip; a holiday with no dates to come offers to add some. */
function DatesCell({ holiday, today }: { holiday: Holiday; today: string }) {
  const { t } = useTranslation('schedules');
  const labels = useHolidayLabels();
  const shown = shownDates(holiday, today);
  if (!shown) {
    return (
      <Stack direction="row" spacing={1} sx={{ alignItems: 'center' }}>
        <Hint component="span">{t('holidays.dates_none')}</Hint>
        <Button size="small" component={RouterLink} to={holidayHref(holiday.id)}>
          {t('holidays.add_dates')}
        </Button>
      </Stack>
    );
  }
  const day = shown.yearly ? formatDayOfYear : formatDay;
  let text = t('holidays.dates_next', { range: labels.range(shown) });
  if (shown.status === 'current') {
    text =
      shown.start === shown.end
        ? t('holidays.dates_today')
        : t('holidays.dates_until', { end: day(shown.end) });
  }
  return (
    <Stack direction="row" spacing={1} useFlexGap sx={{ alignItems: 'center', flexWrap: 'wrap' }}>
      <span>{text}</span>
      <StatusChip
        tone={shown.status === 'current' ? 'allowed' : 'neutral'}
        label={t(`holidays.status.${shown.status}`)}
      />
    </Stack>
  );
}

interface NewHoliday {
  name: string;
  day_type: DayType;
}

/** Name and day type; it starts out for Everyone, and its page (opened
 *  once it's added) takes its dates and who it is for. */
function AddHolidayForm() {
  const { t } = useTranslation('schedules');
  const navigate = useNavigate();
  const form = useForm<NewHoliday>({ defaultValues: { name: '', day_type: 'sun' } });
  const fieldErrors = useServerFieldErrors(form.setError, ['name', 'day_type']);
  const create = useActionMutation({
    mutationFn: holidaysApi.create,
    invalidate: HOLIDAY_INVALIDATE,
    onSuccess: async (result) => {
      await navigate(holidayHref(result.id));
    },
    onError: fieldErrors,
  });
  return (
    <Stack
      component="form"
      direction={{ xs: 'column', md: 'row' }}
      spacing={1}
      useFlexGap
      noValidate
      aria-label={t('holidays.add_title')}
      sx={{ alignItems: { md: 'flex-start' }, my: 1 }}
      onSubmit={(e) =>
        void form.handleSubmit((v) => {
          create.mutate({ ...v, access: { ...EMPTY_ACCESS, is_global: true } });
        })(e)
      }
    >
      <RhfTextField
        control={form.control}
        name="name"
        size="small"
        label={t('holidays.name')}
        placeholder={t('holidays.name_placeholder')}
        rules={{ required: t('required') }}
        sx={{ minWidth: 220 }}
      />
      <RhfTextField
        control={form.control}
        name="day_type"
        select
        size="small"
        label={t('holidays.day_type.label')}
        sx={{ minWidth: 240 }}
      >
        {DAY_TYPES.map((d) => (
          <MenuItem key={d} value={d}>
            {t(`holidays.day_type.${d}`)}
          </MenuItem>
        ))}
      </RhfTextField>
      <Button type="submit" variant="contained" disabled={create.isPending}>
        {t('holidays.add_submit')}
      </Button>
    </Stack>
  );
}

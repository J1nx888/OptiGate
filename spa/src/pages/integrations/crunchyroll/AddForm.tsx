import Button from '@mui/material/Button';
import Checkbox from '@mui/material/Checkbox';
import FormControl from '@mui/material/FormControl';
import FormControlLabel from '@mui/material/FormControlLabel';
import FormGroup from '@mui/material/FormGroup';
import FormHelperText from '@mui/material/FormHelperText';
import FormLabel from '@mui/material/FormLabel';
import Stack from '@mui/material/Stack';
import { type Control, Controller, useForm } from 'react-hook-form';
import { Trans, useTranslation } from 'react-i18next';

import {
  CRUNCHYROLL_INVALIDATE,
  crunchyrollApi,
  type CrunchyrollPerson,
  type CrunchyrollView,
} from '@/api/endpoints/integrations';
import { AppLink } from '@/components/AppLink';
import { Hint } from '@/components/SectionCard';
import { ShowFields } from '@/components/ShowFields';
import { NO_SHOW, SHOW_FIELD_NAMES, showInput } from '@/components/showForm';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useServerFieldErrors } from '@/hooks/useServerFieldErrors';

interface AddShowForm {
  existing_series_id: string | null;
  url: string;
  name: string;
  user_ids: number[];
}

const EMPTY: AddShowForm = { ...NO_SHOW, user_ids: [] };

/** Approves a show, picked from the known ones or by its link, for the
 *  children chosen. */
export function AddForm({ view, onDone }: { view: CrunchyrollView; onDone: () => void }) {
  const { t } = useTranslation('integrations');
  const form = useForm<AddShowForm>({ defaultValues: EMPTY });
  const approve = useActionMutation({
    mutationFn: crunchyrollApi.approve,
    invalidate: CRUNCHYROLL_INVALIDATE,
    onSuccess: onDone,
    onError: useServerFieldErrors(form.setError, [...SHOW_FIELD_NAMES, 'user_ids']),
  });

  if (view.users.length === 0) {
    return (
      <Hint>
        <Trans
          t={t}
          i18nKey="crunchyroll.add.no_users"
          components={{ a: <AppLink to="/users" /> }}
        />
      </Hint>
    );
  }

  const submit = form.handleSubmit((values) => {
    approve.mutate({ user_ids: values.user_ids, ...showInput(values) });
  });
  return (
    <Stack
      component="form"
      spacing={1.5}
      noValidate
      aria-label={t('crunchyroll.page.add')}
      onSubmit={(e) => void submit(e)}
    >
      <Stack
        direction={{ xs: 'column', md: 'row' }}
        spacing={1}
        useFlexGap
        sx={{ alignItems: { md: 'center' }, flexWrap: 'wrap' }}
      >
        <ShowFields
          control={form.control}
          known={view.known_series}
          pickerLabel={t('crunchyroll.add.pick_known')}
          pickerEmpty={t('crunchyroll.add.pick_empty')}
        />
      </Stack>
      <ForWhom control={form.control} people={view.users} />
      <Hint>{t('crunchyroll.add.hint')}</Hint>
      <div>
        <Button type="submit" variant="contained" disabled={approve.isPending}>
          {t('crunchyroll.add.submit')}
        </Button>
      </div>
    </Stack>
  );
}

/** A tick box per child. */
function ForWhom({
  control,
  people,
}: {
  control: Control<AddShowForm>;
  people: CrunchyrollPerson[];
}) {
  const { t } = useTranslation('integrations');
  return (
    <Controller
      name="user_ids"
      control={control}
      render={({ field, fieldState }) => (
        <FormControl component="fieldset" error={Boolean(fieldState.error)}>
          <FormLabel component="legend">{t('crunchyroll.add.for')}</FormLabel>
          <FormGroup row>
            {people.map((person) => (
              <FormControlLabel
                key={person.id}
                label={person.display_name}
                control={
                  <Checkbox
                    checked={field.value.includes(person.id)}
                    onChange={(e) => {
                      field.onChange(
                        e.target.checked
                          ? [...field.value, person.id]
                          : field.value.filter((id) => id !== person.id),
                      );
                    }}
                  />
                }
              />
            ))}
          </FormGroup>
          {fieldState.error && <FormHelperText>{fieldState.error.message}</FormHelperText>}
        </FormControl>
      )}
    />
  );
}

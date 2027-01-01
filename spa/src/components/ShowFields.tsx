import { type Control, Controller, type Path } from 'react-hook-form';
import { useTranslation } from 'react-i18next';

import type { Show } from '@/api/endpoints/users';

import { EntityPicker } from './EntityPicker';
import { RhfTextField } from './form/RhfTextField';
import { Hint } from './SectionCard';
import type { ShowFieldValues } from './showForm';

/** The picker (only when there are shows on record), "or", the URL and the
 *  name. Shared by the person's Shows card and the Crunchyroll page. */
export function ShowFields<T extends ShowFieldValues>({
  control,
  known,
  pickerLabel,
  pickerEmpty,
}: {
  control: Control<T>;
  known: Show[];
  pickerLabel: string;
  pickerEmpty: string;
}) {
  const { t } = useTranslation('integrations');
  return (
    <>
      {known.length > 0 && (
        <>
          <Controller
            name={'existing_series_id' as Path<T>}
            control={control}
            render={({ field }) => (
              <div style={{ minWidth: 260 }}>
                <EntityPicker
                  label={pickerLabel}
                  emptyText={pickerEmpty}
                  options={known.map((s) => ({ id: s.series_id, label: s.series_name }))}
                  value={field.value}
                  onChange={field.onChange}
                />
              </div>
            )}
          />
          <Hint component="span">{t('crunchyroll.or')}</Hint>
        </>
      )}
      <RhfTextField
        control={control}
        name={'url' as Path<T>}
        type="url"
        size="small"
        label={t('crunchyroll.url')}
        sx={{ flex: 1, minWidth: 260 }}
      />
      <RhfTextField
        control={control}
        name={'name' as Path<T>}
        size="small"
        label={t('crunchyroll.name')}
      />
    </>
  );
}

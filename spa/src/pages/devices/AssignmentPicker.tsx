import { useTranslation } from 'react-i18next';

import type { AssignmentOption } from '@/api/endpoints/devices';
import { EntityPicker, type PickerOption } from '@/components/EntityPicker';

/** One control for Unassigned / Ignore / a kid / a group (the classic
 *  DEVICE_ASSIGNMENT_SELECT); the value is the composite string the
 *  server decodes ("", "ignored", "user:5", "group:2"). */
export function AssignmentPicker({
  options,
  value,
  onChange,
}: {
  options: AssignmentOption[];
  value: string;
  onChange: (value: string) => void;
}) {
  const { t } = useTranslation('devices');
  const items: PickerOption<string>[] = options.map((o) => ({
    id: o.id,
    label:
      o.kind === 'none'
        ? t('assignment.none')
        : o.kind === 'ignored'
          ? t('assignment.ignored')
          : t(o.kind === 'user' ? 'assignment.option_user' : 'assignment.option_group', {
              label: o.label ?? '',
            }),
  }));
  return (
    <div style={{ minWidth: 240, maxWidth: 320 }}>
      <EntityPicker<string>
        label={t('assignment.label')}
        placeholder={t('assignment.placeholder')}
        options={items}
        value={value}
        onChange={(next) => {
          onChange(next ?? '');
        }}
      />
    </div>
  );
}

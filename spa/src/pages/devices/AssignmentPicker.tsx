import Box from '@mui/material/Box';
import { useTranslation } from 'react-i18next';

import type { AssignmentOption } from '@/api/endpoints/devices';
import { EntityPicker, type PickerOption } from '@/components/EntityPicker';
import { Hint } from '@/components/SectionCard';

/** The order they are asked in: whose, then the two that are nobody's. */
const KINDS: AssignmentOption['kind'][] = ['user', 'group', 'none', 'ignored'];

/** "Whose is it?": a child, a group, the whole house or not filtered. The
 *  value is the string the server decodes ("user:5", "group:2", "",
 *  "ignored"); null while nothing is picked. */
export function AssignmentPicker({
  options,
  value,
  onChange,
}: {
  options: AssignmentOption[];
  value: string | null;
  onChange: (value: string | null) => void;
}) {
  const { t } = useTranslation('devices');
  const items: PickerOption<string>[] = options
    .toSorted((a, b) => KINDS.indexOf(a.kind) - KINDS.indexOf(b.kind))
    .map(({ id, kind, label }) => ({ id, label: t(`whose.${kind}`, { name: label ?? '' }) }));
  const picked = options.find((option) => option.id === value);
  return (
    <Box sx={{ width: 260, maxWidth: '100%' }}>
      <EntityPicker<string>
        label={t('whose.label')}
        options={items}
        value={value}
        onChange={onChange}
      />
      {picked?.kind === 'none' && <Hint role="status">{t('whose.none_hint')}</Hint>}
    </Box>
  );
}

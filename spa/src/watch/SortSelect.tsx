import ToggleButton from '@mui/material/ToggleButton';
import ToggleButtonGroup from '@mui/material/ToggleButtonGroup';
import { useTranslation } from 'react-i18next';

import type { VideoSort } from './sort';

export function SortSelect({
  value,
  onChange,
  options = ['newest', 'oldest'],
}: {
  value: VideoSort;
  onChange: (sort: VideoSort) => void;
  options?: readonly VideoSort[];
}) {
  const { t } = useTranslation('watch');
  return (
    <ToggleButtonGroup
      size="small"
      exclusive
      value={value}
      aria-label={t('sort.label')}
      sx={{ mb: 1.5 }}
      onChange={(_e, next: VideoSort | null) => {
        if (next) onChange(next);
      }}
    >
      {options.map((option) => (
        <ToggleButton key={option} value={option}>
          {t(`sort.${option}`)}
        </ToggleButton>
      ))}
    </ToggleButtonGroup>
  );
}

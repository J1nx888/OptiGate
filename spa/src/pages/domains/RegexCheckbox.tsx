import Checkbox from '@mui/material/Checkbox';
import FormControlLabel from '@mui/material/FormControlLabel';
import { useTranslation } from 'react-i18next';

/** A regex checkbox (with the classic explanatory title) for RHF forms. */
export function RegexCheckbox({
  checked,
  onChange,
}: {
  checked: boolean;
  onChange: (checked: boolean) => void;
}) {
  const { t } = useTranslation('domains');
  return (
    <FormControlLabel
      title={t('regex.title')}
      control={
        <Checkbox
          checked={checked}
          onChange={(e) => {
            onChange(e.target.checked);
          }}
        />
      }
      label={t('regex.label')}
    />
  );
}

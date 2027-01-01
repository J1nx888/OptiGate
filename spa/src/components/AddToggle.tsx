import Button, { type ButtonProps } from '@mui/material/Button';
import { useTranslation } from 'react-i18next';

/** The button that opens a form to add something. While the form is open it
 *  cancels, so it can't be taken for the form's own button. */
export function AddToggle({
  label,
  adding,
  variant = 'contained',
  onChange,
}: {
  label: string;
  adding: boolean;
  variant?: ButtonProps['variant'];
  onChange: (adding: boolean) => void;
}) {
  const { t } = useTranslation();
  return (
    <Button
      variant={adding ? 'text' : variant}
      size="small"
      aria-expanded={adding}
      onClick={() => {
        onChange(!adding);
      }}
    >
      {adding ? t('actions.cancel') : label}
    </Button>
  );
}

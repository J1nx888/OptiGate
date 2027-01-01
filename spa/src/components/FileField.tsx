import { faFileArrowUp } from '@fortawesome/free-solid-svg-icons';
import { FontAwesomeIcon } from '@fortawesome/react-fontawesome';
import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import { useRef } from 'react';
import { useTranslation } from 'react-i18next';

interface FileFieldProps {
  label: string;
  accept: string;
  file: File | null;
  onChange: (file: File | null) => void;
  disabled?: boolean;
}

/** A file picker: a button that opens the browser's file dialog, and the
 *  chosen file's name next to it. The <input type="file"> itself is hidden
 *  and outside the button (a focusable control nested in another fails
 *  axe's nested-interactive rule); it keeps the label for tests. */
export function FileField({ label, accept, file, onChange, disabled = false }: FileFieldProps) {
  const { t } = useTranslation();
  const input = useRef<HTMLInputElement>(null);
  return (
    <Stack direction="row" spacing={1} sx={{ alignItems: 'center', flexWrap: 'wrap' }}>
      <Button
        variant="outlined"
        size="small"
        disabled={disabled}
        startIcon={<FontAwesomeIcon icon={faFileArrowUp} />}
        onClick={() => {
          input.current?.click();
        }}
      >
        {label}
      </Button>
      <input
        ref={input}
        type="file"
        accept={accept}
        disabled={disabled}
        aria-label={label}
        hidden
        onChange={(e) => {
          onChange(e.target.files?.[0] ?? null);
          // The browser says nothing when the input's own file is chosen
          // again, so the same file could never be sent twice.
          e.target.value = '';
        }}
      />
      <Typography variant="body2" color="text.secondary" sx={{ wordBreak: 'break-all' }}>
        {file ? file.name : t('file.none')}
      </Typography>
    </Stack>
  );
}

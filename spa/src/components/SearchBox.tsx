import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

interface SearchBoxProps {
  initial: string;
  placeholder: string;
  onSearch: (q: string) => void;
}

/** Server-side search: submits on Enter / the Search button (like the
 *  legacy GET forms); onSearch usually calls params.update({ q }). */
export function SearchBox({ initial, placeholder, onSearch }: SearchBoxProps) {
  const { t } = useTranslation();
  const [value, setValue] = useState(initial);
  return (
    <Stack
      component="form"
      direction="row"
      spacing={1}
      role="search"
      onSubmit={(e) => {
        e.preventDefault();
        onSearch(value.trim());
      }}
    >
      <TextField
        type="search"
        value={value}
        onChange={(e) => {
          setValue(e.target.value);
        }}
        placeholder={placeholder}
        slotProps={{ htmlInput: { 'aria-label': placeholder } }}
        sx={{ maxWidth: 320, flex: 1 }}
      />
      <Button type="submit">{t('actions.search')}</Button>
      {initial && (
        <Button
          onClick={() => {
            setValue('');
            onSearch('');
          }}
        >
          {t('actions.clear')}
        </Button>
      )}
    </Stack>
  );
}

import TextField from '@mui/material/TextField';

/** Narrows the rows of a list that is all on the page. */
export function FindBox({
  label,
  value,
  onChange,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <TextField
      type="search"
      size="small"
      value={value}
      onChange={(e) => {
        onChange(e.target.value);
      }}
      placeholder={label}
      slotProps={{ htmlInput: { 'aria-label': label } }}
      sx={{ maxWidth: 280 }}
    />
  );
}

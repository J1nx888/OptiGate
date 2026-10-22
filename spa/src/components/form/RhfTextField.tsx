import TextField, { type TextFieldProps } from '@mui/material/TextField';
import {
  type Control,
  Controller,
  type FieldValues,
  type Path,
  type RegisterOptions,
} from 'react-hook-form';

type Props<T extends FieldValues> = Omit<
  TextFieldProps,
  'name' | 'value' | 'onChange' | 'onBlur'
> & {
  name: Path<T>;
  control: Control<T>;
  rules?: RegisterOptions<T, Path<T>>;
};

/** MUI's TextField forwards `ref` to its root <div>, so React Hook Form's
 *  ref must go to the input via `inputRef`. Use this for every text field. */
export function RhfTextField<T extends FieldValues>({
  name,
  control,
  rules,
  helperText,
  ...rest
}: Props<T>) {
  return (
    <Controller
      name={name}
      control={control}
      rules={rules}
      render={({ field: { ref, ...field }, fieldState }) => (
        <TextField
          {...rest}
          {...field}
          inputRef={ref}
          error={Boolean(fieldState.error)}
          helperText={fieldState.error?.message ?? helperText}
        />
      )}
    />
  );
}

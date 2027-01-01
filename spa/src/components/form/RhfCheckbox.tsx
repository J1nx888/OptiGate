import Checkbox from '@mui/material/Checkbox';
import FormControlLabel from '@mui/material/FormControlLabel';
import type { ReactNode } from 'react';
import { type Control, Controller, type FieldValues, type Path } from 'react-hook-form';

interface Props<T extends FieldValues> {
  name: Path<T>;
  control: Control<T>;
  label: ReactNode;
  /** A tooltip on the whole label. */
  title?: string;
}

/** A labelled checkbox bound to a boolean form field. Use this for every
 *  plain one; a checkbox that asks first (the device's SSL-bump confirm)
 *  keeps its own Controller. */
export function RhfCheckbox<T extends FieldValues>({ name, control, label, title }: Props<T>) {
  return (
    <Controller
      name={name}
      control={control}
      render={({ field }) => (
        <FormControlLabel
          title={title}
          label={label}
          control={
            <Checkbox
              checked={field.value === true}
              onChange={(e) => {
                field.onChange(e.target.checked);
              }}
            />
          }
        />
      )}
    />
  );
}

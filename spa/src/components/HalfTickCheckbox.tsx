import Checkbox from '@mui/material/Checkbox';

/** Ticks a whole list, half ticked while only some of it is. MUI says "half"
 *  to screen readers only in `aria-checked`, which has to match the browser's
 *  own state of the box. */
export function HalfTickCheckbox({
  all,
  some,
  label,
  onChange,
}: {
  all: boolean;
  some: boolean;
  /** Left out where a label is around it. */
  label?: string;
  onChange: (ticked: boolean) => void;
}) {
  const half = some && !all;
  return (
    <Checkbox
      checked={all}
      indeterminate={half}
      onChange={(event) => {
        onChange(event.target.checked);
      }}
      slotProps={{
        input: {
          'aria-label': label,
          ref: (box: HTMLInputElement | null) => {
            if (box) box.indeterminate = half;
          },
        },
      }}
    />
  );
}

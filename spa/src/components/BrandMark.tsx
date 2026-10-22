import Box from '@mui/material/Box';

import mark from '@/assets/optigate-mark.webp';

/** The OptiGate shield, cut from spa/design/brand/optigate-logo.webp (owner's
 *  brand graphics). Decorative: the app name is always shown as text next
 *  to it, so it has an empty alt. */
export function BrandMark({ size }: { size: number }) {
  return (
    <Box
      component="img"
      src={mark}
      alt=""
      width={size}
      height={size}
      sx={{ display: 'block', flexShrink: 0 }}
    />
  );
}

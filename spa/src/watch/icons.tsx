import SvgIcon, { type SvgIconProps } from '@mui/material/SvgIcon';

/** The Watch page's own two icons (Material Design paths; the icon package
 *  isn't a dependency of this app). Decorative: the buttons carry text. */
export function RequestsIcon(props: SvgIconProps) {
  return (
    <SvgIcon {...props}>
      <path d="M21 6h-2v9H6v2c0 .55.45 1 1 1h11l4 4V7c0-.55-.45-1-1-1zm-4 6V3c0-.55-.45-1-1-1H3c-.55 0-1 .45-1 1v14l4-4h10c.55 0 1-.45 1-1z" />
    </SvgIcon>
  );
}

export function ManageIcon(props: SvgIconProps) {
  return (
    <SvgIcon {...props}>
      <path d="M3 17v2h6v-2H3zM3 5v2h10V5H3zm10 16v-2h8v-2h-8v-2h-2v6h2zM7 9v2H3v2h4v2h2V9H7zm14 4v-2H11v2h10zm-6-4h2V7h4V5h-4V3h-2v6z" />
    </SvgIcon>
  );
}

export function StarIcon(props: SvgIconProps) {
  return (
    <SvgIcon {...props}>
      <path d="M12 17.27 18.18 21l-1.64-7.03L22 9.24l-7.19-.61L12 2 9.19 8.63 2 9.24l5.46 4.73L5.82 21z" />
    </SvgIcon>
  );
}

export function StarOutlineIcon(props: SvgIconProps) {
  return (
    <SvgIcon {...props}>
      <path d="m22 9.24-7.19-.62L12 2 9.19 8.63 2 9.24l5.46 4.73L5.82 21 12 17.27 18.18 21l-1.63-7.03L22 9.24zM12 15.4l-3.76 2.27 1-4.28-3.32-2.88 4.38-.38L12 6.1l1.71 4.04 4.38.38-3.32 2.88 1 4.28L12 15.4z" />
    </SvgIcon>
  );
}

export function DoneIcon(props: SvgIconProps) {
  return (
    <SvgIcon {...props}>
      <path d="M9 16.17 4.83 12l-1.42 1.41L9 19 21 7l-1.41-1.41z" />
    </SvgIcon>
  );
}

import Typography from '@mui/material/Typography';

/** "Title (subtitle)" heading text, like the classic cards' muted suffix. */
export function CardTitle({ title, subtitle }: { title: string; subtitle?: string }) {
  return (
    <>
      {title}
      {subtitle && (
        <Typography component="span" variant="body2" color="text.secondary" sx={{ ml: 1 }}>
          {subtitle}
        </Typography>
      )}
    </>
  );
}

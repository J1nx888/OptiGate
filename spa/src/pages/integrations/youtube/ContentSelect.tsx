import TextField from '@mui/material/TextField';
import { useTranslation } from 'react-i18next';

import type { ChannelContent } from '@/api/endpoints/youtube';

const CONTENTS: readonly ChannelContent[] = ['videos', 'both', 'shorts'];

interface ContentSelectProps {
  value: ChannelContent;
  onChange: (content: ChannelContent) => void;
  /** Read out for the control; also shown above it when `showLabel` is set. */
  label: string;
  showLabel?: boolean;
  disabled?: boolean;
}

/** What an approved channel covers: its videos, those and its Shorts, or
 *  its Shorts only. */
export function ContentSelect({
  value,
  onChange,
  label,
  showLabel = false,
  disabled = false,
}: ContentSelectProps) {
  const { t } = useTranslation('integrations');

  return (
    <TextField
      select
      size="small"
      label={showLabel ? label : undefined}
      value={value}
      disabled={disabled}
      // Room for the longest label.
      sx={{ minWidth: showLabel ? 280 : undefined }}
      slotProps={{
        htmlInput: { 'aria-label': label },
        select: { native: true },
      }}
      onChange={(e) => {
        onChange(e.target.value as ChannelContent);
      }}
    >
      {CONTENTS.map((option) => (
        <option key={option} value={option}>
          {t(`youtube.approved.content_${option}`)}
        </option>
      ))}
    </TextField>
  );
}

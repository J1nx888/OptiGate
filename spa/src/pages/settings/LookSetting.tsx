import { useColorScheme } from '@mui/material/styles';
import ToggleButton from '@mui/material/ToggleButton';
import ToggleButtonGroup from '@mui/material/ToggleButtonGroup';
import { useTranslation } from 'react-i18next';

import { Hint } from '@/components/SectionCard';

import { DEFAULT_LOOK, LOOKS } from './shared';

/** Light, dark or as the device, in this browser. */
export function LookSetting() {
  const { t } = useTranslation('settings');
  // MUI keeps the choice per browser (localStorage, guarded) and applies it
  // at once; not household configuration, so not in the database (D19-4).
  const { mode, setMode } = useColorScheme();
  return (
    <>
      <ToggleButtonGroup
        exclusive
        size="small"
        value={mode ?? DEFAULT_LOOK}
        aria-label={t('interface.appearance')}
        onChange={(_e, next: (typeof LOOKS)[number] | null) => {
          if (next) setMode(next);
        }}
        sx={{ my: 1 }}
      >
        {LOOKS.map((value) => (
          <ToggleButton key={value} value={value}>
            {t(`interface.appearance_${value}`)}
          </ToggleButton>
        ))}
      </ToggleButtonGroup>
      <Hint>{t('interface.appearance_hint')}</Hint>
    </>
  );
}

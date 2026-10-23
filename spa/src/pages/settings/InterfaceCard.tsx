import { useColorScheme } from '@mui/material/styles';
import ToggleButton from '@mui/material/ToggleButton';
import ToggleButtonGroup from '@mui/material/ToggleButtonGroup';
import { useTranslation } from 'react-i18next';

import { Hint, SectionCard } from '@/components/SectionCard';
const MODES = ['system', 'light', 'dark'] as const;
const DEFAULT_MODE = MODES[0];

/** General page: Appearance. (The classic/new switch went with the
 *  classic pages, the internal planning notes.) */
export function InterfaceCard() {
  const { t } = useTranslation('settings');
  // MUI keeps the choice per browser (localStorage, guarded) and applies it
  // at once; not household configuration, so not in the database (D19-4).
  const { mode, setMode } = useColorScheme();
  return (
    <SectionCard title={t('interface.appearance')}>
      <ToggleButtonGroup
        exclusive
        size="small"
        value={mode ?? DEFAULT_MODE}
        aria-label={t('interface.appearance')}
        onChange={(_e, next: (typeof MODES)[number] | null) => {
          if (next) setMode(next);
        }}
        sx={{ my: 1 }}
      >
        {MODES.map((value) => (
          <ToggleButton key={value} value={value}>
            {value === 'light'
              ? t('interface.appearance_light')
              : value === 'dark'
                ? t('interface.appearance_dark')
                : t('interface.appearance_system')}
          </ToggleButton>
        ))}
      </ToggleButtonGroup>
      <Hint>{t('interface.appearance_hint')}</Hint>
    </SectionCard>
  );
}

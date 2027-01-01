import { faBars, type IconDefinition } from '@fortawesome/free-solid-svg-icons';
import { FontAwesomeIcon } from '@fortawesome/react-fontawesome';
import Badge from '@mui/material/Badge';
import BottomNavigationAction from '@mui/material/BottomNavigationAction';
import Paper from '@mui/material/Paper';
import Stack from '@mui/material/Stack';
import { useTranslation } from 'react-i18next';
import { Link as RouterLink } from 'react-router';

import { useMetaQuery } from '@/api/endpoints/meta';
import { BOTTOM_BAR, isInGroup } from '@/navigation';

import { BOTTOM_BAR_HEIGHT } from './constants';
import { useHealthAlert } from './navAlerts';
import { useNavLabel } from './useNavLabel';
import { useRouteTitleKey } from './useRouteTitleKey';

/** A phone's way around, under the thumb: the daily pages, and More for the
 *  whole menu, which carries the Health alert while the menu is closed. */
export function BottomBar({ onMore }: { onMore: () => void }) {
  const { t } = useTranslation('nav');
  const title = useNavLabel();
  const current = useRouteTitleKey();
  const health = useHealthAlert();
  const waiting = useMetaQuery().data?.needs_parent ?? 0;

  const icon = (image: IconDefinition, badge?: React.ReactNode, color?: 'error' | 'warning') => (
    <Badge color={color ?? 'warning'} badgeContent={badge} sx={{ mb: 0.5 }}>
      <FontAwesomeIcon icon={image} />
    </Badge>
  );

  return (
    <Paper
      component="nav"
      square
      elevation={3}
      aria-label={t('quick_navigation')}
      sx={{ position: 'fixed', bottom: 0, left: 0, right: 0, zIndex: 'appBar' }}
    >
      <Stack direction="row" sx={{ height: BOTTOM_BAR_HEIGHT }}>
        {BOTTOM_BAR.map((page) => {
          const here = current === page.key;
          const inside = page.group !== undefined && isInGroup(current, page.group);
          return (
            <BottomNavigationAction
              key={page.key}
              component={RouterLink}
              to={page.to}
              showLabel
              label={page.group ? t(`groups.${page.group}`) : title(page.key)}
              icon={icon(page.icon, page.key === 'home' ? waiting : undefined)}
              aria-current={here ? 'page' : inside || undefined}
              sx={{ minWidth: 0, color: here || inside ? 'primary.main' : 'text.primary' }}
            />
          );
        })}
        <BottomNavigationAction
          showLabel
          label={t('more')}
          icon={icon(faBars, health ? '!' : undefined, health?.color)}
          aria-label={health ? `${t('more')} (${t('health')}: ${health.text})` : undefined}
          onClick={onMore}
          sx={{ minWidth: 0, color: 'text.primary' }}
        />
      </Stack>
    </Paper>
  );
}

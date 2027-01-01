import { faEllipsisVertical } from '@fortawesome/free-solid-svg-icons';
import { FontAwesomeIcon } from '@fortawesome/react-fontawesome';
import IconButton from '@mui/material/IconButton';
import Menu from '@mui/material/Menu';
import MenuItem from '@mui/material/MenuItem';
import { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';

import { type Deletion, useAskToDelete } from '@/hooks/useAskToDelete';

/** At the top of a child's, device's or group's page: what a parent does
 *  rarely but shouldn't have to look for. */
export function MoreMenu({ name, deletion }: { name: string; deletion: Deletion }) {
  const { t } = useTranslation('common');
  const ask = useAskToDelete(deletion);
  const menuId = useId();
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  const open = anchor !== null;
  const close = () => {
    setAnchor(null);
  };
  return (
    <>
      <IconButton
        size="small"
        aria-label={t('more_menu', { name })}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? menuId : undefined}
        onClick={(event) => {
          setAnchor(event.currentTarget);
        }}
        sx={{ width: 34, height: 34 }}
      >
        <FontAwesomeIcon icon={faEllipsisVertical} />
      </IconButton>
      <Menu id={menuId} anchorEl={anchor} open={open} onClose={close}>
        <MenuItem
          disabled={deletion.busy}
          sx={{ color: 'error.main' }}
          onClick={() => {
            close();
            void ask();
          }}
        >
          {deletion.title}
        </MenuItem>
      </Menu>
    </>
  );
}

import Badge from '@mui/material/Badge';
import Box from '@mui/material/Box';
import Tab from '@mui/material/Tab';
import Tabs from '@mui/material/Tabs';
import { visuallyHidden } from '@mui/utils';
import { Activity, type ReactNode, useId, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { type Location, Navigate, useLocation, useSearchParams } from 'react-router';

export interface PageTab {
  /** Its name in the address: `?tab=<id>`. */
  id: string;
  label: string;
  /** What waits for a parent in it. */
  count?: number;
  /** Sections a link's #hash can name, which open this tab. */
  anchors?: string[];
  content: ReactNode;
}

const PARAM = 'tab';

/** A long page's parts, one shown at a time (internal #771). The address names the
 *  open one, so a link or a reload comes back to it; without a name it is
 *  the one the #hash is in, else the first. A part once opened stays, hidden,
 *  so what a parent typed in it is there when they come back. */
export function PageTabs({ label, tabs }: { label: string; tabs: PageTab[] }) {
  const { t } = useTranslation('common');
  const id = useId();
  const { hash, state } = useLocation() as Location<unknown>;
  const [params, setParams] = useSearchParams();
  const named = tabs.find((tab) => tab.id === params.get(PARAM));
  const linked = tabs.find((tab) => tab.anchors?.includes(hash.slice(1)));
  const open = named ?? linked ?? tabs[0];
  const [opened, setOpened] = useState<readonly string[]>([]);
  if (!open) return null;
  if (!opened.includes(open.id)) setOpened([...opened, open.id]);
  const isShown = (tab: PageTab) => tab.id === open.id || opened.includes(tab.id);
  const panelId = (tab: PageTab) => `${id}-panel-${tab.id}`;

  // Named from here on, so a search in the part, which drops the #hash,
  // stays in it.
  const naming = new URLSearchParams(params);
  naming.set(PARAM, open.id);

  return (
    <>
      {!named && linked && (
        <Navigate replace to={{ search: naming.toString(), hash }} state={state} />
      )}
      <Tabs
        value={open.id}
        onChange={(_event, next: string) => {
          setParams(
            (before) => {
              before.set(PARAM, next);
              return before;
            },
            { replace: true },
          );
        }}
        variant="scrollable"
        // Not on phones, where they would cover the tab a link opens.
        scrollButtons="auto"
        aria-label={label}
        sx={{
          mb: 2,
          borderBottom: 1,
          borderColor: 'divider',
          // MUI's gray is too faint on the page's background (WCAG AA).
          '& .MuiTab-root:not(.Mui-selected)': { color: 'text.primary' },
        }}
      >
        {tabs.map((tab) => (
          <Tab
            key={tab.id}
            value={tab.id}
            id={`${id}-tab-${tab.id}`}
            aria-controls={isShown(tab) ? panelId(tab) : undefined}
            label={
              <Badge color="warning" badgeContent={tab.count} sx={{ pr: tab.count ? 1.5 : 0 }}>
                {tab.label}
                {Boolean(tab.count) && (
                  <>
                    {' '}
                    <Box component="span" sx={visuallyHidden}>
                      {t('tab_waiting', { count: tab.count })}
                    </Box>
                  </>
                )}
              </Badge>
            }
          />
        ))}
      </Tabs>
      {tabs.filter(isShown).map((tab) => (
        <Activity key={tab.id} mode={tab.id === open.id ? 'visible' : 'hidden'}>
          <Box role="tabpanel" id={panelId(tab)} aria-labelledby={`${id}-tab-${tab.id}`}>
            {tab.content}
          </Box>
        </Activity>
      ))}
    </>
  );
}

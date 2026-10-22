import { create } from 'zustand';
import { persist } from 'zustand/middleware';

import { safeJSONStorage } from './safeStorage';

export type SortDirection = 'asc' | 'desc';
export interface TableSort {
  column: string;
  direction: SortDirection;
}

interface UiState {
  sidebarCollapsed: boolean;
  openNavGroups: Record<string, boolean>;
  tableSorts: Record<string, TableSort>;
  openSections: Record<string, boolean>;
  toggleSidebar: () => void;
  setNavGroupOpen: (group: string, open: boolean) => void;
  setTableSort: (tableId: string, sort: TableSort) => void;
  setSectionOpen: (id: string, open: boolean) => void;
}

/** Per-browser display preferences only -- never app data (same rule the
 *  legacy BASE scripts followed). */
export const useUiStore = create<UiState>()(
  persist(
    (set) => ({
      sidebarCollapsed: false,
      openNavGroups: {},
      tableSorts: {},
      openSections: {},
      toggleSidebar: () => {
        set((s) => ({ sidebarCollapsed: !s.sidebarCollapsed }));
      },
      setNavGroupOpen: (group, open) => {
        set((s) => ({ openNavGroups: { ...s.openNavGroups, [group]: open } }));
      },
      setTableSort: (tableId, sort) => {
        set((s) => ({ tableSorts: { ...s.tableSorts, [tableId]: sort } }));
      },
      setSectionOpen: (id, open) => {
        set((s) => ({ openSections: { ...s.openSections, [id]: open } }));
      },
    }),
    { name: 'og_ui', storage: safeJSONStorage, version: 1 },
  ),
);

import { create } from 'zustand';

import type { Notice } from '@/api/types';

export interface QueuedNotice extends Notice {
  id: number;
}

interface NoticeState {
  queue: QueuedNotice[];
  push: (notice: Notice) => void;
  dismiss: (id: number) => void;
}

let nextId = 1;

export const useNoticeStore = create<NoticeState>()((set) => ({
  queue: [],
  push: (notice) => {
    set((s) => ({ queue: [...s.queue, { ...notice, id: nextId++ }] }));
  },
  dismiss: (id) => {
    set((s) => ({ queue: s.queue.filter((n) => n.id !== id) }));
  },
}));

/** Outside React (mutation callbacks). */
export const pushNotice = (notice: Notice) => {
  useNoticeStore.getState().push(notice);
};

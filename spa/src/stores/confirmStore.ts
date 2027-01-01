import { create } from 'zustand';

export interface ConfirmRequest {
  title: string;
  body: string;
  /** What will happen, one line each, listed under the body. */
  points?: string[];
  confirmLabel: string;
  /** "Cancel" when left out. */
  cancelLabel?: string;
  destructive: boolean;
}

interface ConfirmState {
  request: (ConfirmRequest & { resolve: (ok: boolean) => void }) | null;
  open: (request: ConfirmRequest) => Promise<boolean>;
  close: (ok: boolean) => void;
}

export const useConfirmStore = create<ConfirmState>()((set, get) => ({
  request: null,
  open: (request) =>
    new Promise<boolean>((resolve) => {
      get().request?.resolve(false); // a second prompt cancels the first
      set({ request: { ...request, resolve } });
    }),
  close: (ok) => {
    get().request?.resolve(ok);
    set({ request: null });
  },
}));

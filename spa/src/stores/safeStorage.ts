import { createJSONStorage, type StateStorage } from 'zustand/middleware';

// localStorage can throw (private mode, storage disabled). Display
// preferences must never break the page, same as the legacy scripts'
// try/catch around every localStorage call.
const guarded: StateStorage = {
  getItem: (name) => {
    try {
      return window.localStorage.getItem(name);
    } catch {
      return null;
    }
  },
  setItem: (name, value) => {
    try {
      window.localStorage.setItem(name, value);
    } catch {
      /* not remembered, still works */
    }
  },
  removeItem: (name) => {
    try {
      window.localStorage.removeItem(name);
    } catch {
      /* ignore */
    }
  },
};

export const safeJSONStorage = createJSONStorage(() => guarded);

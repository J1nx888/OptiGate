import { createContext, useContext, useEffect } from 'react';

/** Told by a dialog's content whether it holds text nobody saved or sent. */
export const UnsavedText = createContext<(unsaved: boolean) => void>(() => undefined);

/** The dialog this is in, if any, asks before it closes while `unsaved`. */
export function useUnsavedText(unsaved: boolean) {
  const report = useContext(UnsavedText);
  useEffect(() => {
    report(unsaved);
    return () => {
      report(false);
    };
  }, [report, unsaved]);
}

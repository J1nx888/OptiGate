import { useEffect, useState } from 'react';

const SETTLE_MS = 300;

/** `value` once it has stopped changing for a moment, so a request isn't
 *  sent for every key pressed. */
export function useSettledValue<T>(value: T): T {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => {
      setSettled(value);
    }, SETTLE_MS);
    return () => {
      clearTimeout(timer);
    };
  }, [value]);
  return settled;
}

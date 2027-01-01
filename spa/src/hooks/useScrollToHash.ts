import { useEffect } from 'react';
import { useLocation } from 'react-router';

/** Jumps to the element the URL's #hash names, once the data has loaded. */
export function useScrollToHash(loaded: boolean) {
  const { hash } = useLocation();
  useEffect(() => {
    if (!loaded || !hash) return;
    document.getElementById(hash.slice(1))?.scrollIntoView({ block: 'start' });
  }, [loaded, hash]);
}

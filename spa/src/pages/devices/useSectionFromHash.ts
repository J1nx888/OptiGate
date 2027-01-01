import { useEffect } from 'react';
import { useLocation } from 'react-router';

import { useUiStore } from '@/stores/uiStore';

import { isPhoneSection, rememberedAs } from './sections';

/** Opens the group the address's #hash names and scrolls to it, again on
 *  every visit to the link. */
export function useSectionFromHash() {
  const { hash, key } = useLocation();
  const setSectionOpen = useUiStore((s) => s.setSectionOpen);
  useEffect(() => {
    const name = hash.slice(1);
    if (!name) return;
    if (isPhoneSection(name)) setSectionOpen(rememberedAs(name), true);
    document.getElementById(name)?.scrollIntoView({ block: 'start' });
  }, [hash, key, setSectionOpen]);
}

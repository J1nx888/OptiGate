import { screen, within } from '@testing-library/react';

import { useUiStore } from '@/stores/uiStore';

import { rememberedAs, RULES_SECTIONS } from './sections';

/** For the tests of what is inside the Rules page's folding sections:
 *  every one starts open. */
export function unfoldAll() {
  const sections = Object.values(RULES_SECTIONS).flat();
  useUiStore.setState({
    openSections: Object.fromEntries(sections.map((section) => [rememberedAs(section), true])),
  });
}

/** One of them, by its title; its heading holds how it stands too. */
export function fold(title: string) {
  const heading = screen.getByRole('heading', { name: new RegExp(`^${title}`), level: 2 });
  const root = heading.closest('.MuiAccordion-root');
  if (!(root instanceof HTMLElement)) throw new Error(`${title} doesn't fold`);
  return within(root);
}

export async function findFold(title: string) {
  await screen.findByRole('heading', { name: new RegExp(`^${title}`), level: 2 });
  return fold(title);
}

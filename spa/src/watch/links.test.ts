import { describe, expect, it } from 'vitest';

import { linkParts } from './links';

describe('linkParts', () => {
  it('turns http(s) addresses into links and leaves the rest as text', () => {
    expect(linkParts('Plans: https://example.com/a?b=1. Enjoy!')).toEqual([
      { text: 'Plans: ' },
      { text: 'https://example.com/a?b=1', href: 'https://example.com/a?b=1' },
      { text: '. Enjoy!' },
    ]);
  });

  it('never links another scheme or a broken address', () => {
    expect(linkParts('javascript:alert(1) and http://')).toEqual([
      { text: 'javascript:alert(1) and http://' },
    ]);
  });

  it('handles text with no links', () => {
    expect(linkParts('Just words')).toEqual([{ text: 'Just words' }]);
  });
});

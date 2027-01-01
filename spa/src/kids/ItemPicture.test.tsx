import { fireEvent, render } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { ItemPicture } from './ItemPicture';

const COVER = 'https://img.example.com/cover.jpg';

function pictureIn(container: HTMLElement): HTMLImageElement {
  const picture = container.querySelector('img');
  if (!picture) throw new Error('no picture');
  return picture;
}

function load(kind: string, width: number) {
  const { container } = render(<ItemPicture kind={kind} url={COVER} />);
  const picture = pictureIn(container);
  Object.defineProperty(picture, 'naturalWidth', { value: width });
  fireEvent.load(picture);
  return container;
}

describe('ItemPicture', () => {
  it("shows a book's cover upright, telling its host nothing", () => {
    const picture = load('book', 500).querySelector('img');
    expect(picture).toHaveAttribute('src', COVER);
    expect(picture).toHaveAttribute('referrerpolicy', 'no-referrer');
    expect(picture).toHaveStyle({ width: '40px', height: '60px' });
  });

  it('takes a 1-pixel cover for no cover', () => {
    const container = load('book', 1);
    expect(container.querySelector('img')).toBeNull();
    expect(container.querySelector('svg')).toBeInTheDocument();
  });

  it('keeps a 2-pixel cover', () => {
    expect(load('book', 2).querySelector('img')).toBeInTheDocument();
  });

  it('shows the icon when a cover fails to load', () => {
    const { container } = render(<ItemPicture kind="book" url={COVER} />);
    fireEvent.error(pictureIn(container));
    expect(container.querySelector('img')).toBeNull();
    expect(container.querySelector('svg')).toBeInTheDocument();
  });

  it('shows the icon for a book without a cover', () => {
    const { container } = render(<ItemPicture kind="book" url={null} />);
    expect(container.querySelector('svg')).toBeInTheDocument();
  });

  it('shows nothing for anything else without a picture', () => {
    const { container } = render(<ItemPicture kind="channel" url={null} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("leaves another kind's picture as it is, however small", () => {
    const picture = load('channel', 1).querySelector('img');
    expect(picture).toHaveStyle({ width: '56px', height: '32px', opacity: 1 });
  });

  it('takes a size, and fades a hidden thing', () => {
    const { container } = render(
      <ItemPicture kind="video" url={COVER} wide={{ width: 72, height: 40 }} faded />,
    );
    expect(container.querySelector('img')).toHaveStyle({
      width: '72px',
      height: '40px',
      opacity: 0.5,
    });
  });
});

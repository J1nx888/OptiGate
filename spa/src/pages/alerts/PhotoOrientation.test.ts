import { describe, expect, it } from 'vitest';

import { PhotoOrientation } from './PhotoOrientation';

const WIDTH = 3;
const HEIGHT = 2;

/** A stored 3 by 2 picture, and how each EXIF rotation must look once turned
 *  (the EXIF specification's own wording: where row 0 and column 0 are seen). */
const STORED = ['abc', 'def'];
const TURNED: [rotation: number, seen: string[]][] = [
  [1, ['abc', 'def']],
  [2, ['cba', 'fed']],
  [3, ['fed', 'cba']],
  [4, ['def', 'abc']],
  [5, ['ad', 'be', 'cf']],
  [6, ['da', 'eb', 'fc']],
  [7, ['fc', 'eb', 'da']],
  [8, ['cf', 'be', 'ad']],
];

/** Draws the stored picture cell by cell, each at where the transform puts its middle. */
function draw(rotation: number): string[] {
  const orientation = new PhotoOrientation(rotation);
  const size = orientation.size(WIDTH, HEIGHT);
  const [a, b, c, d, e, f] = orientation.transform(WIDTH, HEIGHT);
  const seen = Array.from({ length: size.height }, () => Array<string>(size.width).fill('?'));
  STORED.forEach((row, y) => {
    Array.from(row).forEach((cell, x) => {
      const across = Math.floor(a * (x + 0.5) + c * (y + 0.5) + e);
      const down = Math.floor(b * (x + 0.5) + d * (y + 0.5) + f);
      const line = seen[down];
      if (line) line[across] = cell;
    });
  });
  return seen.map((line) => line.join(''));
}

describe('PhotoOrientation', () => {
  it.each(TURNED)('rotation %i shows the picture the right way up', (rotation, seen) => {
    expect(draw(rotation)).toEqual(seen);
  });

  it.each([1, 6])(
    'keeps a large photo within a canvas, all of it in view (rotation %i)',
    (rotation) => {
      const orientation = new PhotoOrientation(rotation);
      const [width, height] = [12000, 9000];
      const size = orientation.size(width, height);
      const [a, b, c, d, e, f] = orientation.transform(width, height);

      expect(Math.max(size.width, size.height)).toBe(PhotoOrientation.MAX_SIDE);
      const corners = [
        [0, 0],
        [width, 0],
        [0, height],
        [width, height],
      ].map(([x = 0, y = 0]) => [a * x + c * y + e, b * x + d * y + f]);
      expect(Math.min(...corners.map(([x = NaN]) => x))).toBeCloseTo(0);
      expect(Math.max(...corners.map(([x = NaN]) => x))).toBeCloseTo(size.width);
      expect(Math.min(...corners.map(([, y = NaN]) => y))).toBeCloseTo(0);
      expect(Math.max(...corners.map(([, y = NaN]) => y))).toBeCloseTo(size.height);
    },
  );

  it.each([0, 9, 1.5])('refuses rotation %d', (rotation) => {
    expect(() => new PhotoOrientation(rotation)).toThrow(RangeError);
  });
});

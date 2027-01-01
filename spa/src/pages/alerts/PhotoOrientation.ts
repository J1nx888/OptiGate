/** How a photo is turned, as EXIF counts it (1 to 8). The phone removes the
 *  EXIF before sending and gives only this number (internal #534, design note 4.7). */
export class PhotoOrientation {
  /** What a mobile browser's canvas still holds. */
  static readonly MAX_SIDE = 4096;

  private static readonly FIRST_ON_ITS_SIDE = 5;

  /** Where the stored picture's axes point once turned: x to (a, b), y to (c, d). */
  private static readonly AXES: readonly (readonly [number, number, number, number])[] = [
    [1, 0, 0, 1],
    [-1, 0, 0, 1],
    [-1, 0, 0, -1],
    [1, 0, 0, -1],
    [0, 1, 1, 0],
    [0, 1, -1, 0],
    [0, -1, -1, 0],
    [0, -1, 1, 0],
  ];

  private readonly axes: readonly [number, number, number, number];

  private readonly onItsSide: boolean;

  constructor(rotation: number) {
    const axes = PhotoOrientation.AXES[rotation - 1];
    if (!axes) throw new RangeError('a rotation is 1 to 8');
    this.axes = axes;
    this.onItsSide = rotation >= PhotoOrientation.FIRST_ON_ITS_SIDE;
  }

  /** The size to draw a stored picture at: turned, and small enough for a canvas. */
  size(width: number, height: number): { width: number; height: number } {
    const scale = this.scale(width, height);
    const [across, down] = this.onItsSide ? [height, width] : [width, height];
    return { width: Math.round(across * scale), height: Math.round(down * scale) };
  }

  /** A canvas transform that draws the stored picture turned and scaled, all of it in view. */
  transform(
    width: number,
    height: number,
  ): [a: number, b: number, c: number, d: number, e: number, f: number] {
    const scale = this.scale(width, height);
    const [a, b, c, d] = this.axes;
    return [
      a * scale,
      b * scale,
      c * scale,
      d * scale,
      Math.max(0, -a * width, -c * height) * scale,
      Math.max(0, -b * width, -d * height) * scale,
    ];
  }

  private scale(width: number, height: number): number {
    return Math.min(1, PhotoOrientation.MAX_SIDE / Math.max(width, height));
  }
}

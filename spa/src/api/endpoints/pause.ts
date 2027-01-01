/** Whose pause holds a device: the widest one, which is the one to end. */
export interface Pause {
  by: 'house' | 'person' | 'device';
  since: string;
}

/** The pause of a child or a group. `by` is null while they aren't paused as a
 *  whole, though some of their devices may be. */
export type SharedPause = (Pause | { by: null; since: null }) & {
  /** Their devices that are filtered, and how many of those are paused. */
  device_count: number;
  paused_count: number;
};

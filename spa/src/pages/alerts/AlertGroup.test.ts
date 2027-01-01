import { describe, expect, it } from 'vitest';

import { AlertGroup } from './AlertGroup';
import { listed, textAlert } from './alertFixtures';

const ids = (groups: AlertGroup[]) => groups.map(({ alerts }) => alerts.map(({ id }) => id));
const on = (day: number) => `2026-12-${String(day).padStart(2, '0')}T14:00:00Z`;

describe('AlertGroup', () => {
  it('puts the same child, type and contact together, newest first', () => {
    const groups = AlertGroup.of([
      textAlert({ id: 1, found_at: on(17) }),
      textAlert({ id: 2, found_at: on(20) }),
      textAlert({ id: 3, found_at: on(20), party: 'Sam' }),
      textAlert({ id: 4, found_at: on(20), category: 'drugs' }),
      textAlert({ id: 5, found_at: on(20), user_id: 6, person: 'Ben' }),
    ]);

    expect(ids(groups)).toEqual([[2, 1], [3], [4], [5]]);
  });

  it('starts another more than 3 days before the newest, so it never grows into a chain', () => {
    const daily = [20, 19, 18, 17, 16].map((day) => textAlert({ id: day, found_at: on(day) }));

    expect(ids(AlertGroup.of(daily))).toEqual([[20, 19, 18, 17], [16]]);
  });

  it('never groups self-harm, and puts it first', () => {
    const groups = AlertGroup.of([
      textAlert({ id: 1, found_at: on(20) }),
      textAlert({ id: 2, found_at: on(18), self_harm: true }),
      textAlert({ id: 3, found_at: on(19), self_harm: true }),
    ]);

    expect(ids(groups)).toEqual([[3], [2], [1]]);
  });

  it("groups a child's phones, but not two phones that are nobody's", () => {
    const nobody = { user_id: null, person: null };
    const groups = AlertGroup.of([
      textAlert({ id: 1 }),
      textAlert({ id: 2, device_id: 2, device: "Ava's tablet" }),
      textAlert({ id: 3, ...nobody }),
      textAlert({ id: 4, device_id: 2, ...nobody }),
    ]);

    expect(ids(groups)).toEqual([[1, 2], [3], [4]]);
    expect(groups[0]?.devices).toEqual(["Ava's phone", "Ava's tablet"]);
    expect(groups[1]?.name).toBe("Ava's phone");
  });

  it('says which kinds of thing they were found in', () => {
    const [group] = AlertGroup.of([
      listed({ id: 1, found_in: 'picture' }),
      listed({ id: 2, found_in: 'video' }),
      listed({ id: 3, found_in: 'picture' }),
    ]);

    expect(group?.media).toEqual(['picture', 'video']);
  });
});

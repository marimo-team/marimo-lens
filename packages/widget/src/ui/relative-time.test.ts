import { expect, test } from "vite-plus/test";

import { formatMoment, formatWhen } from "@/ui/relative-time";

const at = (day: number, hour: number, minute = 0) =>
  new Date(2026, 9, day, hour, minute).getTime();
const iso = (time: number) => new Date(time).toISOString();

test.each([
  { when: "just now", from: at(21, 10, 0), now: at(21, 10, 0) + 30_000 },
  { when: "4 min", from: at(21, 10, 0), now: at(21, 10, 4) },
  { when: "2 hr", from: at(21, 8, 0), now: at(21, 10, 30) },
  { when: "yesterday", from: at(20, 9, 0), now: at(21, 12, 0) },
  { when: "Oct 19", from: at(19, 23, 0), now: at(21, 8, 0) },
  { when: "Dec 2025", from: new Date(2025, 11, 28, 9).getTime(), now: at(21, 8, 0) },
])("formatWhen says $when", ({ when, from, now }) => {
  expect(formatWhen(iso(from), now)).toBe(when);
});

test("formatMoment says a time today and a date and time another day", () => {
  const now = at(21, 15, 0);

  expect(formatMoment(iso(at(21, 13, 35)), now)).toBe("at 1:35 PM");
  expect(formatMoment(iso(at(20, 13, 35)), now)).toBe("on Oct 20, 1:35 PM");
});

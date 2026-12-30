// Lens writes its interface in English, so times read in English beside it.
const LOCALE = "en";
const day = new Intl.DateTimeFormat(LOCALE, { month: "short", day: "numeric" });
const monthInYear = new Intl.DateTimeFormat(LOCALE, { year: "numeric", month: "short" });
const exact = new Intl.DateTimeFormat(LOCALE, {
  month: "short",
  day: "numeric",
  hour: "numeric",
  minute: "2-digit",
});
const exactInYear = new Intl.DateTimeFormat(LOCALE, {
  year: "numeric",
  month: "short",
  day: "numeric",
  hour: "numeric",
  minute: "2-digit",
});

const timeOfDay = new Intl.DateTimeFormat(LOCALE, { hour: "numeric", minute: "2-digit" });

const MINUTE = 60_000;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;

/**
 * Say how long ago something happened, compactly: "just now", "4 min", "2 hr",
 * "yesterday", "Sep 8", or "Dec 2025" for another year. Every value fits the
 * requests sheet's time column.
 */
export function formatWhen(value: string, now: number): string {
  const time = Date.parse(value);
  if (Number.isNaN(time)) {
    return value;
  }
  const elapsed = now - time;
  if (elapsed < MINUTE) {
    return "just now";
  }
  if (elapsed < HOUR) {
    return `${Math.floor(elapsed / MINUTE)} min`;
  }
  if (elapsed < DAY) {
    return `${Math.floor(elapsed / HOUR)} hr`;
  }
  const date = new Date(time);
  if (calendarDays(date, new Date(now)) === 1) {
    return "yesterday";
  }
  return date.getFullYear() === new Date(now).getFullYear()
    ? day.format(date)
    : monthInYear.format(date);
}

/** Give the exact time for a title or a detail line, with its year when that is not this year. */
export function formatExactTime(value: string): string {
  const time = Date.parse(value);
  if (Number.isNaN(time)) {
    return value;
  }
  const date = new Date(time);
  return date.getFullYear() === new Date().getFullYear()
    ? exact.format(date)
    : exactInYear.format(date);
}

function calendarDays(earlier: Date, later: Date): number {
  const start = Date.UTC(earlier.getFullYear(), earlier.getMonth(), earlier.getDate());
  const end = Date.UTC(later.getFullYear(), later.getMonth(), later.getDate());
  return Math.round((end - start) / DAY);
}

/** Say when something happened, as "at 1:35 PM" today, or "on Nov 7, 1:35 PM" another day. */
export function formatMoment(value: string, now: number): string {
  const time = Date.parse(value);
  if (Number.isNaN(time)) {
    return value;
  }
  return calendarDays(new Date(time), new Date(now)) === 0
    ? `at ${timeOfDay.format(new Date(time))}`
    : `on ${formatExactTime(value)}`;
}

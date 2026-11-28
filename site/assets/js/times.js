// Prices that change with the time (ADR 0026, owner's request of 28 November 2026). A
// connector whose lowest price changes only with the time of day or the day of the week
// names its prices through the week (sch) in data/locations.geojson's schedules: a list of
// bands [start, low, lvat, lt, high], each holding from minute `start` of the week in UK
// time (Monday 00:00 is 0) until the next one starts. low, lvat and lt are the connector's
// lowest price, VAT basis and label then, worded by the pipeline; high is the highest price
// per kWh including VAT of its pay at the charger tariffs then, for the maximum price
// filter. A band with no low (no tariff gives a price per kWh then) keeps the connector's
// own label, and one with no high keeps its ppk. The map uses the band for now, or for the
// day and time the visitor picks under "Prices at". Nothing here touches storage.

export const MINUTES_IN_DAY = 24 * 60;
export const MINUTES_IN_WEEK = 7 * MINUTES_IN_DAY;
export const DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"];
export const DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

const SHORT_DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const UK_CLOCK = new Intl.DateTimeFormat("en-GB", {
  timeZone: "Europe/London",
  weekday: "short",
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
});

function finite(value) {
  return typeof value === "number" && Number.isFinite(value);
}

// The minute of the week in UK time, Monday 00:00 being 0, at a moment (now by default).
export function ukMinuteOfWeek(date = new Date()) {
  const parts = Object.fromEntries(UK_CLOCK.formatToParts(date).map((part) => [part.type, part.value]));
  const day = SHORT_DAYS.indexOf(parts.weekday);
  return day * MINUTES_IN_DAY + (Number(parts.hour) % 24) * 60 + Number(parts.minute);
}

// "sat-1830" in the page address, for Saturday at 18:30. Anything else is null, never
// guessed.
export function parseAt(value) {
  const found = /^(mon|tue|wed|thu|fri|sat|sun)-([01]\d|2[0-3])([0-5]\d)$/.exec(value ?? "");
  if (!found) return null;
  return DAYS.indexOf(found[1]) * MINUTES_IN_DAY + Number(found[2]) * 60 + Number(found[3]);
}

export function atValue(minute) {
  const [day, time] = [Math.floor(minute / MINUTES_IN_DAY), minute % MINUTES_IN_DAY];
  return `${DAYS[day]}-${clock(time).replace(":", "")}`;
}

// "18:30" for a minute of the day.
export function clock(time) {
  const hours = String(Math.floor(time / 60)).padStart(2, "0");
  return `${hours}:${String(time % 60).padStart(2, "0")}`;
}

// "Saturday at 18:30" for a minute of the week.
export function whenText(minute) {
  return `${DAY_NAMES[Math.floor(minute / MINUTES_IN_DAY)]} at ${clock(minute % MINUTES_IN_DAY)}`;
}

// "Sat 18:30", for the list.
export function shortWhen(minute) {
  return `${SHORT_DAYS[Math.floor(minute / MINUTES_IN_DAY)]} ${clock(minute % MINUTES_IN_DAY)}`;
}

function bandIndex(bands, minute) {
  let found = 0;
  for (let i = 0; i < bands.length && bands[i][0] <= minute; i += 1) found = i;
  return found;
}

const sameBand = (a, b) => a.slice(1).every((value, i) => value === b[i + 1]);

// When the band holding at `minute` gives way to different prices: a minute of the week
// counted on from `minute`, so it can pass the end of the week (then it is more than
// MINUTES_IN_WEEK). null when the prices never change.
export function nextChange(bands, minute) {
  const at = bandIndex(bands, minute);
  for (let step = 1; step < bands.length; step += 1) {
    const i = (at + step) % bands.length;
    if (!sameBand(bands[i], bands[at])) return bands[i][0] + (i <= at ? MINUTES_IN_WEEK : 0);
  }
  return null;
}

// "until 07:00" on the same day, "until midnight", or "until Monday 07:00".
export function untilText(until, minute) {
  if (until === null || until === undefined) return "";
  const dayEnd = (Math.floor(minute / MINUTES_IN_DAY) + 1) * MINUTES_IN_DAY;
  if (until === dayEnd) return "until midnight";
  if (until < dayEnd) return `until ${clock(until % MINUTES_IN_DAY)}`;
  const wrapped = until % MINUTES_IN_WEEK;
  return `until ${DAY_NAMES[Math.floor(wrapped / MINUTES_IN_DAY)]} ${clock(wrapped % MINUTES_IN_DAY)}`;
}

// The connector as it is priced at `minute`: its fields as they are, or, where it names
// prices through the week, low, lvat, lt and ppk for that time, lvar false (the price
// holds all through the band), timed true and until (nextChange). The connector itself is
// never changed.
export function connectorAt(connector, schedules, minute) {
  const bands = connector.sch ? schedules?.[connector.sch] : null;
  if (!Array.isArray(bands) || !bands.length) return connector;
  const [, low, lvat, lt, high] = bands[bandIndex(bands, minute)];
  const at = { ...connector };
  if (finite(low) && typeof lt === "string" && lt) {
    Object.assign(at, { low, lvat: Boolean(lvat), lvar: false, lt, timed: true, until: nextChange(bands, minute) });
  }
  if (finite(high)) at.ppk = high;
  return at;
}

// Which band holds in each schedule at `minute`, so a timer can tell when any label may
// have changed.
export function bandsAt(schedules, minute) {
  return Object.values(schedules ?? {})
    .map((bands) => (Array.isArray(bands) && bands.length ? bandIndex(bands, minute) : -1))
    .join(",");
}

// The soonest change in any schedule after `minute`, in minutes from it; null when none.
export function minutesToNextChange(schedules, minute) {
  let soonest = null;
  for (const bands of Object.values(schedules ?? {})) {
    if (!Array.isArray(bands) || !bands.length) continue;
    const next = nextChange(bands, minute);
    if (next !== null && (soonest === null || next - minute < soonest)) soonest = next - minute;
  }
  return soonest;
}

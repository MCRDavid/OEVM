import assert from "node:assert/strict";
import { test } from "node:test";

import { cleanCards, ownOffers } from "../../site/assets/js/cards.js";
import { activeCount, defaults, matches, parse, serialise } from "../../site/assets/js/filters.js";
import { priceLabel } from "../../site/assets/js/labels.js";
import { createSettings } from "../../site/assets/js/settings.js";
import {
  MINUTES_IN_WEEK,
  bandsAt,
  connectorAt,
  minutesToNextChange,
  nextChange,
  parseAt,
  ukMinuteOfWeek,
  untilText,
  whenText,
} from "../../site/assets/js/times.js";

const DAY = 24 * 60;
// char.gy's shape, as published on 28 November 2026: 39p weekday nights, 59p weekday days
// and 45p at weekends (vat_not_stated adds 20%).
const WEEK = [];
for (let d = 0; d < 5; d += 1) {
  WEEK.push([d * DAY, 39, true, "39p", 39], [d * DAY + 420, 59, true, "59p", 59]);
}
WEEK.push([5 * DAY, 45, true, "45p", 45]);
const SCHEDULES = { aaaaaaaaaa: WEEK };
const chargy = {
  std: "IEC_62196_T2",
  kw: 5.06,
  cur: "ac",
  price: "priced",
  ppk: 59,
  out: false,
  low: 39,
  lvat: true,
  lvar: true,
  lt: "from 39p",
  sch: "aaaaaaaaaa",
};

test("the UK minute of the week follows the UK clock, summer time included", () => {
  // Monday 1 December 2026, 07:30 UK time (GMT).
  assert.equal(ukMinuteOfWeek(new Date("2026-12-01T07:30:00Z")), DAY + 450);
  // Monday 30 November 2026 at 00:00 is the start of the week.
  assert.equal(ukMinuteOfWeek(new Date("2026-11-30T00:00:00Z")), 0);
  // Saturday 13 June 2026, 18:30 UK time is 17:30 UTC (BST).
  assert.equal(ukMinuteOfWeek(new Date("2026-06-13T17:30:00Z")), 5 * DAY + 1110);
  // Sunday 23:59 UK time.
  assert.equal(ukMinuteOfWeek(new Date("2026-11-29T23:59:00Z")), MINUTES_IN_WEEK - 1);
});

test("a connector is read at a time as its band then gives it", () => {
  const night = connectorAt(chargy, SCHEDULES, 60);
  assert.deepEqual(
    [night.low, night.lvat, night.lvar, night.lt, night.ppk, night.timed, night.until],
    [39, true, false, "39p", 39, true, 420],
  );
  const day = connectorAt(chargy, SCHEDULES, 600);
  assert.deepEqual([day.lt, day.ppk, day.until], ["59p", 59, DAY]);
  // Friday's day rate gives way to the weekend's, and the weekend to Monday night.
  assert.equal(connectorAt(chargy, SCHEDULES, 4 * DAY + 600).until, 5 * DAY);
  assert.equal(connectorAt(chargy, SCHEDULES, 6 * DAY + 600).until, MINUTES_IN_WEEK);
  // The connector as published is never changed.
  assert.equal(chargy.lt, "from 39p");
  // One without a week, or naming a week the file does not hold, stays as it is.
  const plain = { ...chargy, sch: undefined };
  assert.equal(connectorAt(plain, SCHEDULES, 60), plain);
  assert.equal(connectorAt({ ...chargy, sch: "ffffffffff" }, SCHEDULES, 60).lt, "from 39p");
});

test("a band with no price per kWh keeps the connector's own label", () => {
  // A minute no element covers (an end time at 23:59).
  const gaps = { g: [[0, 45, true, "45p", 45], [1439, null, null, null, null], [1440, 45, true, "45p", 45]] };
  const at = connectorAt({ ...chargy, sch: "g" }, gaps, 1439);
  assert.deepEqual([at.lt, at.lvar, at.ppk, at.timed], ["from 39p", true, 59, undefined]);
});

test("the next change skips bands with the same prices, round the end of the week", () => {
  const same = [[0, 30, true, "30p", 30], [420, 60, true, "60p", 60], [5 * DAY, 30, true, "30p", 30]];
  // From Saturday the 30p runs on until Monday 07:00 of the next week.
  assert.equal(nextChange(same, 6 * DAY), MINUTES_IN_WEEK + 420);
  assert.equal(nextChange([[0, 30, true, "30p", 30]], 100), null);
  assert.equal(minutesToNextChange(SCHEDULES, 400), 20);
  assert.equal(minutesToNextChange({}, 400), null);
  assert.notEqual(bandsAt(SCHEDULES, 400), bandsAt(SCHEDULES, 420));
  assert.equal(bandsAt(SCHEDULES, 420), bandsAt(SCHEDULES, 1000));
});

test("times are worded in UK time", () => {
  assert.equal(untilText(420, 60), "until 07:00");
  assert.equal(untilText(DAY, 600), "until midnight");
  assert.equal(untilText(MINUTES_IN_WEEK + 420, 5 * DAY + 60), "until Monday 07:00");
  assert.equal(untilText(null, 60), "");
  assert.equal(whenText(5 * DAY + 1110), "Saturday at 18:30");
});

test("a time for prices is kept in the address, counted, and never saved", () => {
  const state = parse("at=sat-1830");
  assert.equal(state.at, 5 * DAY + 1110);
  assert.equal(serialise(state), "at=sat-1830");
  assert.equal(activeCount(state), 1);
  for (const bad of ["sat-2460", "fri", "sat-930", "SAT-1830", "sat-1830x"]) {
    assert.equal(parse(`at=${bad}`).at, null, bad);
  }
  assert.equal(parseAt("mon-0000"), 0);
  assert.equal(defaults().at, null);
  const stored = new Map();
  const storage = { getItem: (k) => stored.get(k) ?? null, setItem: (k, v) => stored.set(k, v), removeItem: (k) => stored.delete(k) };
  const settings = createSettings(storage);
  assert.ok(settings.save({ ...defaults(), minkw: 50, at: state.at }));
  assert.deepEqual(settings.load(), { ...defaults(), minkw: 50 });
});

test("labels, the list and the maximum price follow the time", () => {
  const props = { op: "chargy", cons: [connectorAt(chargy, SCHEDULES, 60)] };
  const night = priceLabel(props, defaults());
  assert.deepEqual([night.text, night.low, night.timed, night.until], ["39p", 39, true, 420]);
  const day = { op: "chargy", cons: [connectorAt(chargy, SCHEDULES, 600)] };
  assert.equal(priceLabel(day, defaults()).text, "59p");
  // A maximum of 50p keeps it at night and drops it in the day.
  const cheap = { ...defaults(), maxp: 50 };
  assert.ok(matches(props, cheap));
  assert.ok(!matches(day, cheap));
  // A plan the visitor ticked is compared with the price at that time.
  const plan = { id: "x.y", ppk: 45, label: "45p", only_at_some_times: false };
  assert.equal(priceLabel(props, defaults(), [plan]).text, "39p");
  assert.equal(priceLabel(day, defaults(), [plan]).text, "45p");
  assert.equal(priceLabel(day, defaults(), [plan]).timed, false);
  // A percentage off from the visitor's own card is off the price at that time, and holds
  // only until it changes; a price typed in holds at any time.
  const pct = ownOffers("chargy", new Map(), cleanCards([{ id: "c", name: "C", ops: ["chargy"], pct: 10 }]));
  const offDay = priceLabel(day, defaults(), null, pct);
  assert.deepEqual([offDay.text, offDay.timed, offDay.until, offDay.rate.pct], ["53p", true, DAY, 10]);
  const typed = ownOffers("chargy", new Map(), cleanCards([{ id: "c", name: "C", ops: ["chargy"], ac: 50 }]));
  assert.deepEqual([priceLabel(day, defaults(), null, typed).text, priceLabel(day, defaults(), null, typed).timed], ["50p", false]);
});

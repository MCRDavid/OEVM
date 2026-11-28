import assert from "node:assert/strict";
import { test } from "node:test";

import { cleanCards, ownOffers } from "../../site/assets/js/cards.js";
import { defaults } from "../../site/assets/js/filters.js";
import { bestPlans, labelPlans, priceLabel } from "../../site/assets/js/labels.js";

const CCS = "IEC_62196_T2_COMBO";
const TYPE2 = "IEC_62196_T2";

// Kinds of connector as in data/locations.geojson, with their labels from pipeline/pricing.py.
const rapid = { std: CCS, kw: 50, price: "priced", ppk: 92.4, out: false, low: 82.8, lvat: true, lt: "82.8p" };
const slow = { std: TYPE2, kw: 7, price: "priced", ppk: 57.6, out: false, low: 57.6, lvat: true, lt: "57.6p" };
const free = { std: TYPE2, kw: 7, price: "free", ppk: null, out: false, low: null, lvat: null, lt: "Free" };
const noVat = {
  std: TYPE2,
  kw: 5,
  price: "priced",
  ppk: null,
  out: false,
  low: 32.5,
  lvat: false,
  lvar: true,
  lt: "from 32.5p excl. VAT",
};
const unknown = { std: CCS, kw: 50, price: "unknown", ppk: null, out: false, low: null, lvat: null, lt: null };
const site = (...cons) => ({ op: "geniepoint", cons });
const plan = (id, ppk, label = ppk === null ? null : `${ppk}p`) => ({ id, ppk, label, operator_ids: ["geniepoint"] });

test("the label is the lowest price per kWh among the connectors", () => {
  const label = priceLabel(site(rapid, slow), defaults());
  assert.equal(label.text, "57.6p");
  assert.equal(label.low, 57.6);
  assert.equal(label.lvat, true);
  assert.equal(label.plan, null);
});

test("only connectors that match the filters count", () => {
  const label = priceLabel(site(rapid, slow), { ...defaults(), minkw: 50 });
  assert.equal(label.text, "82.8p");
  assert.equal(priceLabel(site(slow), { ...defaults(), plugs: ["ccs"] }), null);
});

test("free comes first, and only from a connector confirmed free", () => {
  assert.equal(priceLabel(site(rapid, free), defaults()).text, "Free");
  assert.equal(priceLabel(site(rapid, free), defaults()).low, null);
  // A label of "Free" anywhere else is never trusted: the price state decides.
  const notFree = { ...unknown, lt: "Free" };
  assert.equal(priceLabel(site(notFree), defaults()), null);
});

test("the lowest figure wins whether or not its VAT is stated, and VAT is never added", () => {
  // 32.5p plus any VAT is still below 82.8p, so the price including VAT is not the cheapest.
  assert.equal(priceLabel(site(noVat, rapid), defaults()).text, "from 32.5p excl. VAT");
  assert.equal(priceLabel(site(noVat), defaults()).text, "from 32.5p excl. VAT");
  // A price including VAT that is not higher wins.
  const vat30 = { ...rapid, low: 30, lt: "30p" };
  const noVat30 = { ...noVat, low: 30, lvar: false, lt: "30p excl. VAT" };
  assert.equal(priceLabel(site(noVat30, vat30), defaults()).text, "30p");
  assert.equal(priceLabel(site(vat30, noVat30), defaults()).text, "30p");
});

test("on a tie, a price that applies all the time comes before one only at some times", () => {
  const some = { ...rapid, std: "CHADEMO", low: 30, lvar: true, lt: "from 30p" };
  const always = { ...slow, low: 30, lvar: false, lt: "30p" };
  assert.equal(priceLabel(site(some, always), defaults()).text, "30p");
  assert.equal(priceLabel(site(always, some), defaults()).text, "30p");
});

test("the sort key puts free first, then lower prices, then the tie breaks", () => {
  const key = (...cons) => priceLabel(site(...cons), defaults()).key;
  const vat30 = { ...rapid, low: 30, lt: "30p" };
  const vat30some = { ...vat30, lvar: true, lt: "from 30p" };
  const noVat30 = { ...noVat, low: 30, lvar: false, lt: "30p excl. VAT" };
  const vat30point1 = { ...rapid, low: 30.1, lt: "30.1p" };
  assert.ok(key(free) < key(vat30));
  assert.ok(key(vat30) < key(vat30some));
  assert.ok(key(vat30some) < key(noVat30));
  assert.ok(key(noVat30) < key(vat30point1));
  assert.ok(key(noVat) < key(slow));
});

test("no price, no label", () => {
  assert.equal(priceLabel(site(unknown), defaults()), null);
  assert.equal(priceLabel(site(), defaults()), null);
  assert.equal(priceLabel({ op: "jolt" }, defaults()), null);
});

test("a ticked plan with a lower fixed price gives the label, and says so", () => {
  const cheap = plan("p.cheap", 39);
  const label = priceLabel(site(rapid), defaults(), cheap);
  assert.equal(label.text, "39p");
  assert.equal(label.plan, cheap);
  // A dearer plan, or one at the same price, leaves the operator's own price.
  assert.equal(priceLabel(site(rapid), defaults(), plan("p.dear", 90)).plan, null);
  assert.equal(priceLabel(site(rapid), defaults(), plan("p.same", 82.8)).plan, null);
  // Free still comes first.
  assert.equal(priceLabel(site(free), defaults(), cheap).text, "Free");
  // A plan dearer than a price whose VAT is not stated leaves that price; a lower one wins.
  assert.equal(priceLabel(site(noVat), defaults(), plan("p.vat", 45)).text, "from 32.5p excl. VAT");
  assert.equal(priceLabel(site(noVat), defaults(), plan("p.vat", 30)).text, "30p");
  // A plan that applies only at some times keeps its "from", worded by the pipeline.
  const offPeak = { ...plan("p.night", 39, "from 39p"), only_at_some_times: true };
  assert.equal(priceLabel(site(rapid), defaults(), offPeak).text, "from 39p");
});

test("a plan needs a connector that matches the filters", () => {
  assert.equal(priceLabel(site(slow), { ...defaults(), minkw: 50 }, plan("p.cheap", 39)), null);
  assert.equal(priceLabel(site(), defaults(), plan("p.cheap", 39)), null);
});

test("only ticked plans with a fixed price including VAT count, the lowest per network", () => {
  const plans = [
    plan("a.dear", 60),
    plan("b.cheap", 45),
    plan("c.discount", null),
    { ...plan("d.elsewhere", 10), operator_ids: ["jolt"] },
    plan("e.unticked", 20),
  ];
  const best = bestPlans(plans, new Set(["a.dear", "b.cheap", "c.discount", "d.elsewhere"]));
  assert.equal(best.get("geniepoint").id, "b.cheap");
  assert.equal(best.get("jolt").id, "d.elsewhere");
  assert.equal(bestPlans(plans, new Set()).size, 0);
  assert.equal(bestPlans(undefined, new Set(["a.dear"])).size, 0);
});

test("no label shows a price above the visitor's maximum price per kWh", () => {
  // Neither has a highest price including VAT (ppk): the pay-at-the-charger price states
  // no VAT. So the filter itself lets them through.
  const appOnly = { ...noVat, low: 82.8, lvat: true, lvar: false, lt: "82.8p" };
  assert.equal(priceLabel(site(appOnly), { ...defaults(), maxp: 50 }), null);
  assert.equal(priceLabel(site(noVat), { ...defaults(), maxp: 30 }), null);
  // A price whose VAT is not stated at the limit or under it can still be shown.
  assert.equal(priceLabel(site(noVat), { ...defaults(), maxp: 32.5 }).text, "from 32.5p excl. VAT");
  // Free and a plan under the limit still count; a plan above it does not.
  assert.equal(priceLabel(site(free), { ...defaults(), maxp: 0 }).text, "Free");
  assert.equal(priceLabel(site(slow), { ...defaults(), maxp: 60 }, plan("p.cheap", 39)).text, "39p");
  assert.equal(priceLabel(site(appOnly, slow), { ...defaults(), maxp: 30 }, plan("p.dear", 45)), null);
});

test("a plan wins a tie on VAT or on applying all the time, and loses a full tie", () => {
  const forty = plan("p.forty", 40);
  const noVat40 = { ...noVat, low: 40, lvar: false, lt: "40p excl. VAT" };
  assert.equal(priceLabel(site(noVat40), defaults(), forty).text, "40p");
  const some40 = { ...slow, low: 40, lvar: true, lt: "from 40p" };
  assert.equal(priceLabel(site(some40), defaults(), forty).text, "40p");
  const always40 = { ...slow, low: 40, lt: "40p" };
  assert.equal(priceLabel(site(always40), defaults(), forty).plan, null);
});

test("of two ticked plans at the same price, the one that applies all the time is used", () => {
  const night = { ...plan("a.night", 40, "from 40p"), only_at_some_times: true };
  const always = plan("b.always", 40);
  assert.equal(bestPlans([night, always], new Set(["a.night", "b.always"])).get("geniepoint").id, "b.always");
  assert.equal(bestPlans([always, night], new Set(["a.night", "b.always"])).get("geniepoint").id, "b.always");
});

// Lidl's feed prices a rapid machine's Type 2 socket at the rapid tariff, and its fast
// chargers at another; Lidl Plus gives a price for each (ADR 0016, amended 28 November
// 2026). The map file names each plan on the connectors that list its tariff.
const lidlFast = { ...plan("lidl.fast", 40), operator_ids: ["lidl"], charger_tariffs: ["COM309"] };
const lidlRapid = { ...plan("lidl.rapid", 59), operator_ids: ["lidl"], charger_tariffs: ["COM311"] };
const onRapid = (con) => ({ ...con, low: 74, lt: "74p", plans: ["lidl.rapid"] });
const onFast = (con) => ({ ...con, low: 55, lt: "55p", plans: ["lidl.fast"] });
const lidl = (...cons) => ({ op: "lidl", cons });

test("a ticked plan for some chargers counts only at connectors that list its tariff", () => {
  const ticked = new Set(["lidl.fast", "lidl.rapid"]);
  const plans = labelPlans([lidlFast, lidlRapid], ticked).get("lidl");
  assert.deepEqual(
    plans.map((p) => p.id),
    ["lidl.fast", "lidl.rapid"],
  );
  // A rapid-only site, AC socket included: the rapid price, not the fast one.
  const worsley = lidl(onRapid({ ...rapid, std: "CHADEMO" }), onRapid(rapid), onRapid({ ...slow, kw: 22 }));
  const label = priceLabel(worsley, defaults(), plans);
  assert.equal(label.text, "59p");
  assert.equal(label.plan, lidlRapid);
  // A site with fast chargers too: the fast price, unless the filters ask for rapid ones.
  const both = lidl(onRapid(rapid), onFast(slow));
  assert.equal(priceLabel(both, defaults(), plans).text, "40p");
  assert.equal(priceLabel(both, { ...defaults(), minkw: 50 }, plans).text, "59p");
  // Not ticked, or on no connector: the operator's own price.
  assert.equal(priceLabel(worsley, defaults(), labelPlans([lidlFast, lidlRapid], new Set(["lidl.fast"])).get("lidl")).text, "74p");
  assert.equal(priceLabel(lidl({ ...rapid, low: 74, lt: "74p" }), defaults(), plans).text, "74p");
});

test("a plan for some chargers is never the best plan for a whole network", () => {
  const all = { ...plan("lidl.all", 70), operator_ids: ["lidl"] };
  const ticked = new Set(["lidl.fast", "lidl.all"]);
  assert.equal(bestPlans([lidlFast, all], ticked).get("lidl").id, "lidl.all");
  assert.deepEqual(
    labelPlans([lidlFast, all], ticked)
      .get("lidl")
      .map((p) => p.id),
    ["lidl.all", "lidl.fast"],
  );
  // The plan for all chargers still counts at a connector the other is not named on.
  assert.equal(priceLabel(lidl(onRapid(rapid)), defaults(), labelPlans([lidlFast, all], ticked).get("lidl")).text, "70p");
});

const dc = { ...rapid, cur: "dc", low: 85, lt: "85p" };
const ac = { ...slow, cur: "ac" };
const rate = (values) => ({ op: "geniepoint", ac: null, dc: null, note: "", ...values });

test("the visitor's own rate gives the label for AC or DC connectors, and says so", () => {
  const label = priceLabel(site(dc, ac), defaults(), null, rate({ dc: 48 }));
  assert.equal(label.text, "48p");
  assert.equal(label.low, 48);
  assert.equal(label.lvat, true);
  assert.deepEqual(label.rate, { op: "geniepoint", value: 48, cur: "dc", card: null, note: "", pct: null });
  assert.equal(label.plan, null);
  // A DC rate never prices an AC connector, nor an AC rate a DC one.
  assert.equal(priceLabel(site(ac), defaults(), null, rate({ dc: 30 })).rate, null);
  assert.equal(priceLabel(site(dc), defaults(), null, rate({ ac: 30 })).rate, null);
  assert.equal(priceLabel(site(dc, ac), defaults(), null, rate({ ac: 50, dc: 90 })).text, "50p");
  // A connector whose feed gives no power_type gets neither.
  assert.equal(priceLabel(site(rapid), defaults(), null, rate({ ac: 30, dc: 30 })).rate, null);
});

test("an own rate follows the filters, the maximum price, and loses to free and full ties", () => {
  // Only connectors that match the filters count.
  assert.equal(priceLabel(site(dc, ac), { ...defaults(), minkw: 50 }, null, rate({ ac: 30 })).text, "85p");
  assert.equal(priceLabel(site(ac), { ...defaults(), minkw: 50 }, null, rate({ ac: 30 })), null);
  // No label shows a price above the visitor's maximum.
  assert.equal(priceLabel(site(ac), { ...defaults(), maxp: 40 }, null, rate({ ac: 45 })), null);
  // Free comes first, and on a full tie the operator's own price is kept, then a plan's.
  assert.equal(priceLabel(site({ ...free, cur: "ac" }), defaults(), null, rate({ ac: 1 })).text, "Free");
  assert.equal(priceLabel(site(dc), defaults(), null, rate({ dc: 85 })).rate, null);
  const tie = priceLabel(site(dc), defaults(), plan("p.cheap", 39), rate({ dc: 39 }));
  assert.equal(tie.plan.id, "p.cheap");
  assert.equal(tie.rate, null);
  assert.equal(priceLabel(site(dc), defaults(), plan("p.cheap", 39), rate({ dc: 38 })).text, "38p");
});

test("the visitor's own cards price a network's connectors, a percentage off its own price", () => {
  const cards = cleanCards([
    { id: "card1", name: "Card A", ops: ["geniepoint"], dc: 70 },
    { id: "card2", name: "Card B", ops: ["geniepoint"], pct: 10, note: "work" },
  ]);
  const offers = ownOffers("geniepoint", new Map(), cards);
  // 10% off the DC connector's 85p is 76.5p, so 77p; Card A's 70p is lower.
  const label = priceLabel(site(dc), defaults(), null, offers);
  assert.equal(label.text, "70p");
  assert.deepEqual(label.rate, { op: "geniepoint", value: 70, cur: "dc", card: "Card A", note: "", pct: null });
  // On AC only Card B gives a figure: 10% off 57.6p is 51.84p, so 52p, the lowest here.
  const slowOnly = priceLabel(site(dc, ac), defaults(), null, offers);
  assert.equal(slowOnly.text, "52p");
  assert.deepEqual(slowOnly.rate, { op: "geniepoint", value: 52, cur: "ac", card: "Card B", note: "work", pct: 10 });
  // A percentage off needs a published price including VAT on that connector.
  const pctOnly = ownOffers("geniepoint", new Map(), cleanCards([{ id: "c", name: "C", ops: ["geniepoint"], pct: 10 }]));
  assert.equal(priceLabel(site({ ...unknown, cur: "dc" }), defaults(), null, pctOnly), null);
  assert.equal(priceLabel(site({ ...noVat, cur: "dc" }), defaults(), null, pctOnly).rate, null);
  assert.equal(priceLabel(site({ ...free, cur: "ac" }), defaults(), null, pctOnly).text, "Free");
});

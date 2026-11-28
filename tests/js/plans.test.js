import assert from "node:assert/strict";
import { test } from "node:test";

import {
  appliesHere,
  breakEven,
  breakEvenText,
  cheaperFor,
  cheaperParts,
  cheapest,
  discounted,
  needsSubscription,
  paidPlans,
  payNowHint,
  payNowStart,
  lowestWithVat,
  penceText,
  plansFor,
  poundsText,
  withheldFor,
  withheldParts,
} from "../../site/assets/js/plans.js";
import { cleanCards, ownOffers } from "../../site/assets/js/cards.js";

const PLANS = [
  { id: "a.discount", operator_ids: ["jolt"], ppk: null, discount_percent: 20, monthly_fee: 0 },
  { id: "b.cheap", operator_ids: ["jolt"], ppk: 39, monthly_fee: 4.99 },
  { id: "c.dear", operator_ids: ["jolt", "chargy"], ppk: 55, monthly_fee: 0 },
  { id: "d.elsewhere", operator_ids: ["chargy"], ppk: 10, monthly_fee: 0 },
  { id: "e.bigger", operator_ids: ["jolt"], ppk: null, discount_percent: 40, monthly_fee: 9.99 },
  { id: "f.unpriced", operator_ids: ["jolt"], ppk: null, discount_percent: null, monthly_fee: null },
  { id: "g.cheap_free", operator_ids: ["jolt"], ppk: 39, monthly_fee: 0 },
];

test("plans for an operator: fixed prices cheapest first, then discounts largest first", () => {
  assert.deepEqual(
    plansFor("jolt", PLANS).map((p) => p.id),
    ["g.cheap_free", "b.cheap", "c.dear", "e.bigger", "a.discount", "f.unpriced"],
  );
  assert.deepEqual(plansFor("nobody", PLANS), []);
  assert.deepEqual(plansFor("jolt", undefined), []);
});

test("a plan for some chargers applies only where a connector lists one of its tariffs", () => {
  const fast = { id: "lidl.fast", operator_ids: ["lidl"], ppk: 40, monthly_fee: 0, charger_tariffs: ["COM309"] };
  const rapid = { id: "lidl.rapid", operator_ids: ["lidl"], ppk: 59, monthly_fee: 0, charger_tariffs: ["COM311"] };
  const every = { id: "x.every", operator_ids: ["lidl"], ppk: 70, monthly_fee: 0 };
  const site = (...ids) => ({ evses: [{ connectors: ids.map((id) => ({ tariff_ids: [id] })) }] });
  const worsley = site("lidl:GB:LDL:COM311", "lidl:GB:LDL:COM311");
  assert.equal(appliesHere(rapid, worsley), true);
  assert.equal(appliesHere(fast, worsley), false);
  assert.equal(appliesHere(every, worsley), true);
  // Matched by exact id, and only in the network's own feed.
  assert.equal(appliesHere(fast, site("lidl:GB:LDL:COM3090")), false);
  assert.equal(appliesHere(fast, site("other:GB:LDL:COM309")), false);
  assert.equal(appliesHere(fast, site("lidl:GB:LDL:COM309")), true);
  assert.equal(appliesHere(fast, {}), false);
  // The details list only the plans that apply; without a location, every plan.
  assert.deepEqual(
    plansFor("lidl", [fast, rapid, every], worsley).map((p) => p.id),
    ["lidl.rapid", "x.every"],
  );
  assert.deepEqual(
    plansFor("lidl", [fast, rapid, every]).map((p) => p.id),
    ["lidl.fast", "lidl.rapid", "x.every"],
  );
});

test("a plan with a monthly fee, or an unpublished one, needs a paid subscription", () => {
  const paid = PLANS.filter(needsSubscription).map((p) => p.id);
  assert.deepEqual(paid, ["b.cheap", "e.bigger", "f.unpriced"]);
});

test("the cheapest way to pay compares only prices that include VAT", () => {
  const tariffs = [
    { state: "priced", includes_vat: true, ppk_low: 49.2 },
    { state: "priced", includes_vat: false, ppk_low: 20 },
    { state: "unknown", includes_vat: null, ppk_low: null },
  ];
  assert.equal(cheapest(tariffs, []).item.ppk_low, 49.2);
  assert.equal(cheapest(tariffs, [PLANS[1]]).item.id, "b.cheap");
  assert.equal(cheapest(tariffs, [PLANS[0]]).kind, "tariff");
  assert.equal(cheapest([], [PLANS[0]]), null);
});

test("break-even: fee divided by the saving per kWh", () => {
  const result = breakEven({ fee: 8.99, payNow: 55, withPlan: 39, kwh: 100 });
  assert.equal(result.saving, 16);
  assert.ok(Math.abs(result.breakEven - 56.1875) < 1e-9);
  assert.ok(Math.abs(result.net - 7.01) < 1e-9);
  assert.match(breakEvenText(result), /pays for itself once you charge 57 kWh a month/);
  assert.match(breakEvenText(result), /save about £7\.01 a month after the fee/);
});

test("a plan that is not cheaper never pays for itself, and a loss is said plainly", () => {
  const never = breakEven({ fee: 5, payNow: 40, withPlan: 45 });
  assert.equal(never.breakEven, null);
  assert.match(breakEvenText(never), /never pays for itself/);
  const loss = breakEven({ fee: 10, payNow: 50, withPlan: 40, kwh: 20 });
  assert.match(breakEvenText(loss), /pay about £8\.00 a month more/);
});

test("missing or negative inputs give no answer rather than a guess", () => {
  assert.equal(breakEven({ fee: Number.NaN, payNow: 50, withPlan: 40 }), null);
  assert.equal(breakEven({ fee: 5, payNow: -1, withPlan: 40 }), null);
  assert.equal(breakEven({ fee: 5, payNow: 50, withPlan: 40, kwh: -3 }), null);
  assert.match(breakEvenText(null), /Enter the monthly fee/);
});

test("discounts and money wording", () => {
  assert.equal(discounted(80, 25), 60);
  assert.equal(discounted(80, 0), null);
  assert.equal(discounted(80, 100), null);
  assert.equal(poundsText(1.005), "£1.01");
  assert.equal(poundsText(12), "£12.00");
  assert.equal(poundsText(-0.5), "minus £0.50");
  assert.equal(penceText(49.25), "49.3p");
  assert.equal(penceText(16), "16p");
});

const WITHHELD = [
  { provider: "Jolt", operator_ids: ["jolt"], website: "https://joltcharge.com/uk/", terms_url: "https://joltcharge.com/uk/terms/" },
  { provider: "Mer UK", operator_ids: ["mer_uk"], website: "https://uk.mer.eco/", terms_url: null },
];

test("operators whose terms keep their own plans off the map are found by operator", () => {
  assert.deepEqual(
    withheldFor("jolt", WITHHELD).map((entry) => entry.provider),
    ["Jolt"],
  );
  assert.deepEqual(withheldFor("chargy", WITHHELD), []);
  assert.deepEqual(withheldFor("jolt", undefined), []);
});

test("the note says plans may exist, why they are not shown, and where to look", () => {
  const text = (parts) => parts.map((part) => (typeof part === "string" ? part : part.text)).join("");
  const [jolt, mer] = WITHHELD.map(withheldParts);
  assert.equal(
    text(jolt),
    "Charging memberships or subscriptions from Jolt may be available here, but Jolt's website terms do not allow them to be republished, so they are not shown. Check Jolt's website or app for details.",
  );
  assert.deepEqual(
    jolt.filter((part) => typeof part !== "string"),
    [
      { url: "https://joltcharge.com/uk/terms/", text: "website terms" },
      { url: "https://joltcharge.com/uk/", text: "Jolt's website" },
    ],
  );
  // Without a terms page, "website terms" is plain text.
  assert.deepEqual(
    mer.filter((part) => typeof part !== "string"),
    [{ url: "https://uk.mer.eco/", text: "Mer UK's website" }],
  );
});

const CHEAPER = {
  provider: "EVYVE",
  operator_ids: ["evyve"],
  website: "https://evyve.co.uk/",
  terms_url: "https://evyve.co.uk/terms-and-conditions/",
  cheaper: [
    {
      headline: "Cheaper in the evyve app",
      text: "than paying by contactless. No subscription needed.",
      only_where_dc: true,
      source_url: "https://evyve.co.uk/pricing/",
      checked: "2026-11-15",
    },
  ],
};
const site = (...types) => ({ evses: [{ connectors: types.map((power_type) => ({ power_type })) }] });

test("a cheaper way to pay direct is said only where there is a charger to compare with", () => {
  assert.equal(cheaperFor(CHEAPER, site("dc", "ac")).length, 1);
  assert.deepEqual(cheaperFor(CHEAPER, site("ac")), []);
  assert.deepEqual(cheaperFor(CHEAPER, undefined), []);
  const anywhere = { ...CHEAPER, cheaper: [{ ...CHEAPER.cheaper[0], only_where_dc: false }] };
  assert.equal(cheaperFor(anywhere, site("ac")).length, 1);
  assert.deepEqual(cheaperFor(WITHHELD[0], site("dc")), []);
});

test("the cheaper note says why no price is shown and links to the operator's own page", () => {
  const parts = cheaperParts(CHEAPER, CHEAPER.cheaper);
  const text = parts.map((part) => (typeof part === "string" ? part : part.text)).join("");
  assert.equal(
    text,
    "According to EVYVE's website when last checked on 15 November 2026. Its website terms do not allow its prices to be shown here, so check EVYVE's website or app before you charge.",
  );
  assert.deepEqual(
    parts.filter((part) => typeof part !== "string"),
    [
      { url: "https://evyve.co.uk/terms-and-conditions/", text: "website terms" },
      { url: "https://evyve.co.uk/pricing/", text: "EVYVE's website" },
    ],
  );
  // Nothing in the note is a price.
  assert.doesNotMatch(text + CHEAPER.cheaper[0].text, /£|\dp\b/);
});

test("the cheaper note gives the oldest check and a possessive that suits the name", () => {
  const ecars = { provider: "ESB ecars", website: "https://esb.ie/", terms_url: null, cheaper: [] };
  const items = [
    { source_url: "https://esb.ie/a", checked: "2026-11-20" },
    { source_url: "https://esb.ie/b", checked: "2026-11-15" },
  ];
  const text = cheaperParts(ecars, items).map((part) => (typeof part === "string" ? part : part.text)).join("");
  assert.equal(
    text,
    "According to ESB ecars' website when last checked on 15 November 2026. Its website terms do not allow its prices to be shown here, so check ESB ecars' website or app before you charge.",
  );
});

test("the charger calculator starts from the lowest price the visitor has there", () => {
  const tariffOptions = [
    { state: "priced", includes_vat: true, ppk_low: 79 },
    { state: "priced", includes_vat: false, ppk_low: 30 },
  ];
  const free = { id: "x.app", name: "App", provider: "X", monthly_fee: 0, ppk: 60 };
  const paid = { id: "x.gold", name: "Gold", provider: "X", monthly_fee: 4.99, ppk: 40 };
  assert.deepEqual(payNowStart({ tariffOptions }), { kind: "tariff", ppk: 79, item: tariffOptions[0] });
  // A ticked plan with a fee is what the calculator weighs up, so it is never the start.
  assert.equal(payNowStart({ tariffOptions, ticked: [paid] }).kind, "tariff");
  assert.deepEqual(payNowStart({ tariffOptions, ticked: [free, paid] }), { kind: "plan", ppk: 60, item: free });
  // Own rates count only for the currents the site has.
  const rate = { ac: 30, dc: 55 };
  assert.deepEqual(payNowStart({ tariffOptions, ticked: [free], rate, currents: ["dc"] }), {
    kind: "rate",
    ppk: 55,
    item: { cur: "dc", pence: 55 },
  });
  assert.equal(payNowStart({ tariffOptions, rate: { ac: 79 }, currents: ["ac"] }).kind, "tariff", "a tie keeps the operator's price");
  assert.equal(payNowStart({ ticked: [free], rate: { dc: 60 }, currents: ["dc"] }).kind, "plan", "then a ticked plan's");
  assert.equal(payNowStart({ tariffOptions: [tariffOptions[1]] }), null);
  assert.equal(payNowStart(), null);
});

test("the charger calculator can start from the visitor's own card, but not one with a fee", () => {
  const tariffOptions = [
    { state: "priced", includes_vat: true, ppk_low: 79 },
    { state: "priced", includes_vat: true, ppk_low: 85 },
    { state: "priced", includes_vat: false, ppk_low: 30 },
  ];
  assert.equal(lowestWithVat(tariffOptions), 79);
  assert.equal(lowestWithVat([tariffOptions[2]]), null);
  const cards = cleanCards([
    { id: "a", name: "Card A", ops: ["ionity"], pct: 10 },
    { id: "b", name: "Card B", ops: ["ionity"], dc: 60, fee: 4.99 },
  ]);
  // Card B has a fee, so the calculator weighs it up instead; Card A takes 10% off 79p.
  const offers = ownOffers("ionity", null, cards, { withFee: false });
  assert.deepEqual(payNowStart({ tariffOptions, rate: offers, currents: ["dc"] }), {
    kind: "rate",
    ppk: 71,
    item: { cur: "dc", pence: 71, card: "Card A", pct: 10 },
  });
  // With no published price including VAT, a percentage off gives nothing.
  assert.equal(payNowStart({ tariffOptions: [tariffOptions[2]], rate: offers, currents: ["dc"] }), null);
  const priced = ownOffers("ionity", null, cleanCards([{ id: "c", name: "Card C", ops: ["ionity"], dc: 50 }]));
  assert.deepEqual(payNowStart({ tariffOptions, rate: priced, currents: ["dc"] }).item, { cur: "dc", pence: 50, card: "Card C" });
});

test("the hint says where the calculator's starting price came from", () => {
  assert.equal(
    payNowHint({ kind: "rate", item: { cur: "dc", pence: 50, card: "Card C" } }),
    "Starts from the DC price you typed in for your card “Card C”.",
  );
  assert.equal(
    payNowHint({ kind: "rate", item: { cur: "dc", pence: 71, card: "Card A", pct: 10 } }),
    "Starts from your card “Card A”: 10% off the lowest published price here, as you typed in.",
  );
  assert.equal(payNowHint(null), "No price including VAT is published here. Enter what you pay.");
  assert.equal(payNowHint({ kind: "tariff" }), "Starts from the lowest published price here that includes VAT.");
  assert.equal(
    payNowHint({ kind: "plan", item: { name: "App", provider: "X" } }),
    "Starts from your plan App from X, the lowest price you have here.",
  );
  assert.equal(
    payNowHint({ kind: "rate", item: { cur: "dc", pence: 55 } }),
    "Starts from your own DC rate for this network, typed in by you.",
  );
});

test("only plans with a monthly fee go in the calculator", () => {
  const plans = [{ monthly_fee: 0 }, { monthly_fee: 4.99 }, { monthly_fee: null }, {}];
  assert.deepEqual(paidPlans(plans), [{ monthly_fee: 4.99 }]);
  assert.deepEqual(paidPlans(undefined), []);
});

test("the general calculator's answer is not about one charger", () => {
  const result = breakEven({ fee: 5, payNow: 79, withPlan: 55 });
  assert.match(breakEvenText(result), /21 kWh a month here or on the networks it covers\./);
  assert.match(breakEvenText(result, { here: false }), /21 kWh a month on the networks it covers\./);
});

// The map page. The list of chargers works on its own; the map is added on top when the
// browser can run it (MapLibre needs WebGL2). Nothing is saved on the device unless the
// visitor turns on "Remember my settings" (see settings.js).

import { subscriptionCalculator } from "./calculator.js";
import { buildCardForm } from "./cardform.js";
import { cardAsPlan, cardsFor, knownCards, ownOffers } from "./cards.js";
import { mapLabelLine, renderDetail, detailUrl } from "./detail.js";
import { activeCount, connectorFilters as connectorFiltersOn, defaults, matches, parse, serialise } from "./filters.js";
import { h } from "./dom.js";
import { allOut, formatKw, plugsSummary, powerBand } from "./format.js";
import { labelPlans, priceLabel } from "./labels.js";
import { liveEntry, liveUrl, withLiveStatuses } from "./live.js";
import { setUpPlaceSearch } from "./placesearch.js";
import { CURRENTS, cleanRates, ratePence, rateSummary } from "./rates.js";
import { createSettings } from "./settings.js";
import {
  DAYS,
  MINUTES_IN_DAY,
  bandsAt,
  clock,
  connectorAt,
  minutesToNextChange,
  shortWhen,
  ukMinuteOfWeek,
} from "./times.js";

const LIST_LIMIT = 200;
// Point colours by power band (format.js, POWER_BANDS), matching app.css. AC points are
// circles and DC points diamonds, so AC and DC are told apart by shape as well as colour.
// Within each shape the colours were picked to stay apart for the common kinds of colour
// blindness, and points grow with power. The letter on each point is white or near black,
// whichever has at least 4.5:1 contrast with the colour.
const BAND_COLOURS = {
  ac: "#7fd4b4",
  ac7: "#3b73bc",
  ac11: "#1d2f6f",
  dc: "#f0c93c",
  dc50: "#e0701c",
  dc100: "#b8287a",
  dc150: "#4b1d6e",
  unknown: "#5c5c5c",
};
const BAND_RADIUS = { ac: 9, ac7: 10, ac11: 11, dc: 11, dc50: 12, dc100: 13, dc150: 14, unknown: 9 };
const DC_BANDS = ["dc", "dc50", "dc100", "dc150"];
const DARK_LETTER = "#1b1b1b";
const BAND_LETTERS = {
  ac: DARK_LETTER,
  ac7: "#ffffff",
  ac11: "#ffffff",
  dc: DARK_LETTER,
  dc50: DARK_LETTER,
  dc100: "#ffffff",
  dc150: "#ffffff",
  unknown: "#ffffff",
};
const CHARGER_LAYERS = ["clusters", "points", "dc-points", "price-labels", "cluster-count", "point-labels"];
// What a press on the map opens a charger's details from.
const CHARGER_TARGETS = ["points", "dc-points", "price-labels", "point-labels"];
const FONT = ["Noto Sans Regular"];
// The rounded box behind each price label: white with a dark edge, or dark with a light
// edge in dark mode, and amber with a thicker edge when the price comes from a plan the
// visitor ticked or their own rate, so it is not told apart by colour alone. Text on each meets 4.5:1
// contrast, and stays at full strength on the faded boxes of points out of service.
const PILLS = {
  light: { fill: "#ffffff", edge: "#24323f", plan: "#ffe08a", text: "#1b1b1b" },
  dark: { fill: "#20252a", edge: "#e8eaed", plan: "#6b4a00", text: "#f4f6f8" },
};
const $ = (id) => document.getElementById(id);
const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const PREFERS_DARK = window.matchMedia("(prefers-color-scheme: dark)");
const WIDE = window.matchMedia("(min-width: 60em)"); // map and list side by side; matches app.css
const MAP_FAILED = "The map could not start in this browser, so chargers are shown as a list.";
const STYLE_FAILED = "The background map could not be loaded, so chargers are shown as a list.";

let storage = null;
try {
  storage = window.localStorage;
} catch {
  storage = null; // blocked by the browser; remembering settings is then unavailable
}
const settings = createSettings(storage);

const app = {
  config: null,
  features: [],
  byKey: new Map(), // each location's properties by its key, for its details
  filtered: [],
  operators: new Map(),
  state: defaults(),
  map: null,
  grouped: null, // whether the map's source currently groups points, once it exists
  area: null,
  place: null, // a place picked in the search box that the map has not shown yet
  mapPending: false,
  lastTrigger: null,
  lastKey: null,
  detailRequest: 0,
  savedOnly: false,
  theme: null, // "light" or "dark" once the visitor picks one; until then the device decides
  plans: [], // data/plans.json; empty if it could not be loaded
  withheld: [], // data/plans.json: operators whose terms keep their own plans off the map
  mine: new Set(), // ids of the plans the visitor says they have
  rates: new Map(), // the visitor's own rates by network id (rates.js, ADR 0035)
  cards: new Map(), // the visitor's own cards by id (cards.js, ADR 0035)
  cardForm: null, // "Your own cards" (cardform.js), once built
  plansCalc: null, // the calculator under "Your charging plans"
  detail: null, // the open location's detail file, so the panel can be redrawn
  schedules: {}, // data/locations.geojson: connectors' prices through the week (times.js)
  timed: [], // { properties, base }: locations with a connector that names such prices
  bandsKey: "", // which band holds in each schedule for the labels shown (bandsAt)
  tick: null, // the timer that moves "now" prices on when a band changes
};

async function loadJson(url) {
  const response = await fetch(url, { credentials: "same-origin" });
  if (!response.ok) throw new Error(`${url}: HTTP ${response.status}`);
  return response.json();
}

// #notice is a status region that stays in the page while empty, so screen readers
// announce text put into it later.
function notice(text) {
  $("notice").textContent = text;
}

// Filters and the page address

function hasFilterParams() {
  const keys = ["minkw", "cur", "plug", "free", "maxp", "unknown", "ok", "priv", "op", "group", "view", "at"];
  const params = new URLSearchParams(window.location.search);
  return keys.some((key) => params.has(key));
}

// Filters loaded from saved settings stay out of the address until the visitor changes
// one, so a reload or bookmark never sends saved settings to the web host.
function writeAddress() {
  const query = app.savedOnly ? "" : serialise(app.state);
  const url = `${window.location.pathname}${query ? `?${query}` : ""}${window.location.hash}`;
  window.history.replaceState(null, "", url);
}

function saveIfRemembered() {
  if ($("remember").checked && !settings.save(app.state, app.theme, [...app.mine], app.rates, app.cards)) {
    $("settings-message").textContent = "Your browser did not allow saving settings.";
  }
}

function stateToForm() {
  const form = $("filters");
  $("minkw").value = String(app.state.minkw);
  $("cur").value = app.state.cur;
  for (const box of form.querySelectorAll('input[name="plug"]')) box.checked = app.state.plugs.includes(box.value);
  for (const box of form.querySelectorAll('input[name="op"]')) box.checked = app.state.ops.includes(box.value);
  $("free").checked = app.state.free;
  $("maxp").value = app.state.maxp === null ? "" : String(app.state.maxp);
  $("unknown").checked = app.state.unknown;
  $("working").checked = app.state.working;
  $("private").checked = app.state.priv;
  $("group").checked = app.state.group;
  $("at-day").value = app.state.at === null ? "" : DAYS[Math.floor(app.state.at / MINUTES_IN_DAY)];
  showActiveFilters();
}

// The quick filters in the header and the count on the Filters button follow the form.
function showActiveFilters() {
  // "Prices at": the time box is used only with a day, and shows the time picked.
  if (app.state.at !== null) $("at-time").value = clock(app.state.at % MINUTES_IN_DAY);
  $("at-time").disabled = app.state.at === null;
  const count = activeCount(app.state);
  $("filter-count").textContent = count ? ` (${count})` : "";
  $("quick-rapid").setAttribute("aria-pressed", String(app.state.minkw >= 50));
  $("quick-free").setAttribute("aria-pressed", String(app.state.free));
  $("quick-working").setAttribute("aria-pressed", String(app.state.working));
  $("toggle-group")?.setAttribute("aria-pressed", String(app.state.group));
  // The out of service count on an open charger's details switches the same filter.
  for (const button of document.querySelectorAll('#detail-body [data-filter="working"]')) {
    button.setAttribute("aria-pressed", String(app.state.working));
  }
}

// Networks without a box yet (the data is still loading) keep their place in the filters.
function formToState() {
  const form = $("filters");
  const query = new URLSearchParams();
  query.set("minkw", $("minkw").value);
  if ($("cur").value) query.set("cur", $("cur").value);
  const plugs = [...form.querySelectorAll('input[name="plug"]:checked')].map((b) => b.value);
  if (plugs.length) query.set("plug", plugs.join(","));
  const boxes = new Set([...form.querySelectorAll('input[name="op"]')].map((b) => b.value));
  const ops = [
    ...[...form.querySelectorAll('input[name="op"]:checked')].map((b) => b.value),
    ...app.state.ops.filter((op) => !boxes.has(op)),
  ];
  if (ops.length) query.set("op", ops.join(","));
  if ($("free").checked) query.set("free", "1");
  if ($("maxp").value.trim() !== "") query.set("maxp", $("maxp").value.trim());
  if (!$("unknown").checked) query.set("unknown", "0");
  if ($("working").checked) query.set("ok", "1");
  if ($("private").checked) query.set("priv", "1");
  if (!$("group").checked) query.set("group", "0");
  if (app.state.view === "list") query.set("view", "list");
  // A day with no time yet starts at the time it is now in the UK.
  const day = $("at-day").value;
  if (day) {
    const time = /^\d{2}:\d{2}$/.test($("at-time").value) ? $("at-time").value : clock(ukMinuteOfWeek() % MINUTES_IN_DAY);
    query.set("at", `${day}-${time.replace(":", "")}`);
  }
  return parse(query.toString());
}

function stateChanged() {
  app.savedOnly = false;
  showActiveFilters();
  writeAddress();
  saveIfRemembered();
  applyFilters();
}

// Data

// Connectors whose prices change with the time are set to the prices for now, or for the
// day and time picked under "Prices at" (times.js, ADR 0026), before the filters and
// labels read them. Each location keeps its connectors as published in app.timed.
function applyTime() {
  const minute = app.state.at ?? ukMinuteOfWeek();
  for (const { properties, base } of app.timed) {
    properties.cons = base.map((connector) => connectorAt(connector, app.schedules, minute));
  }
  app.bandsKey = bandsAt(app.schedules, minute);
  scheduleTick(minute);
}

// While prices are for now, a timer moves them on when the next band starts (checked at
// least every 30 minutes, as timers can run late), and again when the page comes back
// into view.
function scheduleTick(minute) {
  clearTimeout(app.tick);
  app.tick = null;
  if (app.state.at !== null) return;
  const ahead = minutesToNextChange(app.schedules, minute);
  if (ahead === null) return;
  const now = new Date();
  const wait = ahead * 60000 - now.getSeconds() * 1000 - now.getMilliseconds() + 1000;
  app.tick = setTimeout(timeMoved, Math.min(Math.max(wait, 1000), 30 * 60000));
}

function timeMoved() {
  if (app.state.at !== null) return;
  const minute = ukMinuteOfWeek();
  if (bandsAt(app.schedules, minute) === app.bandsKey) scheduleTick(minute);
  else applyFilters();
}

function applyFilters() {
  applyTime();
  app.filtered = app.features.filter((f) => matches(f.properties, app.state));
  labelPrices();
  redrawDetailLabel();
  const source = app.map?.getSource("chargers");
  if (source) source.setData({ type: "FeatureCollection", features: app.filtered });
  applyGrouping();
  renderList();
}

// The visitor's own figures for a network: their own rate for it and their own cards
// that work on it (cards.js), or null.
function ownFor(op) {
  return ownOffers(op, app.rates, app.cards);
}

// Each matching location's price label (labels.js) for the map and the list: lab is the
// text, labk orders labels cheapest first, labplan marks a price from a ticked plan or the
// visitor's own rate or card, labrate one from their own rate or card, and labcard the
// name of the card it came from; labtimed says the price is for this time only (times.js).
// They follow the filters, the time under "Prices at", the plans the visitor ticked
// and their own rates and cards, so they are worked out again whenever any of these change.
function labelPrices() {
  const plans = labelPlans(app.plans, app.mine);
  const own = new Map();
  for (const { properties } of app.filtered) {
    if (!own.has(properties.op)) own.set(properties.op, ownFor(properties.op));
    const label = priceLabel(properties, app.state, plans.get(properties.op), own.get(properties.op));
    if (label) {
      properties.lab = label.text;
      properties.labk = label.key;
      properties.labplan = Boolean(label.plan || label.rate);
      properties.labrate = Boolean(label.rate);
      properties.labtimed = Boolean(label.timed);
      if (label.rate?.card) properties.labcard = label.rate.card;
      else delete properties.labcard;
    } else {
      delete properties.lab;
      delete properties.labk;
      delete properties.labplan;
      delete properties.labrate;
      delete properties.labtimed;
      delete properties.labcard;
    }
  }
}

// Nearby points are drawn as numbered circles unless the visitor turns grouping off.
const CLUSTER = { clusterRadius: 50, clusterMaxZoom: 13 };

function applyGrouping() {
  const source = app.map?.getSource("chargers");
  if (!source || app.grouped === app.state.group) return;
  app.grouped = app.state.group;
  source.setClusterOptions({ cluster: app.state.group, ...CLUSTER });
}

function buildNetworks() {
  const fieldset = $("networks");
  const ops = [...new Set(app.features.map((f) => f.properties.op))].sort((a, b) =>
    (app.operators.get(a) ?? a).localeCompare(app.operators.get(b) ?? b),
  );
  for (const op of ops) {
    fieldset.append(
      h("label", {}, h("input", { type: "checkbox", name: "op", value: op }), ` ${app.operators.get(op) ?? op}`),
    );
  }
}

// A network in a link or saved settings that has no chargers in the data would hide every
// charger while no box is ticked, so it is dropped with a note.
function dropUnknownNetworks() {
  const known = new Set(app.features.map((f) => f.properties.op));
  if (app.state.ops.every((op) => known.has(op))) return;
  app.state.ops = app.state.ops.filter((op) => known.has(op));
  saveIfRemembered();
  notice("A network in your filters has no chargers in the current data, so it was removed from the filters.");
}

// "Your charging plans": the visitor ticks the plans they have, so the details can show
// the cheapest way to pay with them. Saved only with "Remember my settings".
function buildPlanPicker() {
  const fieldset = $("my-plans");
  if (!app.plans.length) {
    // Saved choices are kept: a list that failed to load once must not delete them.
    fieldset.append(h("p", { className: "hint", text: "The list of plans could not be loaded." }));
    return;
  }
  const known = new Set(app.plans.map((plan) => plan.id));
  app.mine = new Set([...app.mine].filter((id) => known.has(id)));
  const providers = [...new Set(app.plans.map((plan) => plan.provider))].sort((a, b) => a.localeCompare(b));
  // One fold per provider, so the list stays short on a phone. A provider with a ticked
  // plan starts open, and its summary says how many are ticked.
  for (const provider of providers) {
    const plans = app.plans.filter((p) => p.provider === provider);
    const count = h("span", { className: "plan-count" });
    const showCount = () => {
      const ticked = plans.filter((plan) => app.mine.has(plan.id)).length;
      count.textContent = ticked ? ` (${ticked} ticked)` : "";
    };
    const group = h("details", { className: "plan-group", open: plans.some((plan) => app.mine.has(plan.id)) });
    group.append(h("summary", {}, `${provider}: ${plans.length === 1 ? "1 plan" : `${plans.length} plans`}`, count));
    for (const plan of plans) {
      const box = h("input", { type: "checkbox", name: "plan", value: plan.id, checked: app.mine.has(plan.id) });
      box.addEventListener("change", () => {
        if (box.checked) app.mine.add(plan.id);
        else app.mine.delete(plan.id);
        showCount();
        saveIfRemembered();
        applyFilters(); // the price labels can change
        redrawDetail();
      });
      group.append(h("label", {}, box, ` ${plan.name}: ${plan.fee_text}; ${plan.price_text}`));
    }
    showCount();
    fieldset.append(group);
  }
}

// The calculator for every plan with a monthly fee, not only those that cover a charger on
// the map, and the visitor's own cards with a fee. The visitor types in what they pay
// now. It is built again when their cards change, staying open if it was.
function renderPlansCalc() {
  const own = [...app.cards.values()].map((card) => cardAsPlan(card)).filter(Boolean);
  const calc = subscriptionCalculator({
    plans: [...app.plans, ...own],
    prefix: "plans-calc",
    summary: "Is a subscription worth it for you?",
    nowHint: "Type in what you pay per kWh now, including VAT: a network's price, your own rate or another plan's.",
    here: false,
  });
  const open = Boolean(app.plansCalc?.open);
  app.plansCalc?.remove();
  app.plansCalc = calc;
  if (calc) {
    calc.open = open;
    $("my-plans").append(calc);
  }
}

// "Your own rates" (ADR 0035): the visitor types in the price per kWh they found they can
// pay a network, for its AC chargers, its DC chargers or both. Kept in memory, and saved
// only with "Remember my settings", like ticked plans.
function networkName(op) {
  return app.operators.get(op) ?? op;
}

function fillRateForm() {
  const rate = app.rates.get($("rate-op").value);
  for (const cur of CURRENTS) $(`rate-${cur}`).value = rate?.[cur] == null ? "" : String(rate[cur]);
  $("rate-note").value = rate?.note ?? "";
}

function chooseRateNetwork(op, focus = "rate-ac") {
  $("rate-op").value = op;
  fillRateForm();
  $("rate-message").textContent = "";
  $(focus).focus();
}

function ratesChanged() {
  renderRateList();
  saveIfRemembered();
  applyFilters(); // the price labels can change
  redrawDetail();
}

function useRates() {
  const op = $("rate-op").value;
  const message = $("rate-message");
  if (!op) {
    message.textContent = "Choose a network first.";
    $("rate-op").focus();
    return;
  }
  const typed = {};
  for (const cur of CURRENTS) {
    const input = $(`rate-${cur}`);
    typed[cur] = ratePence(input.value);
    if (input.validity.badInput || (input.value.trim() !== "" && typed[cur] === null)) {
      message.textContent = `Type the ${cur.toUpperCase()} rate in whole pence from 1 to 300, such as 48, or leave it empty.`;
      input.focus();
      return;
    }
  }
  const name = networkName(op);
  if (typed.ac === null && typed.dc === null) {
    if (!app.rates.has(op)) {
      message.textContent = "Type an AC rate, a DC rate or both.";
      $("rate-ac").focus();
      return;
    }
    app.rates.delete(op);
    message.textContent = `Your rates for ${name} have been removed.`;
  } else {
    const rate = cleanRates([{ op, ...typed, note: $("rate-note").value }]).get(op);
    app.rates.set(op, rate);
    message.textContent = `Your rates for ${name} are now used: ${rateSummary(rate)}.`;
  }
  ratesChanged();
}

function renderRateList() {
  const rates = [...app.rates.values()].sort((a, b) => networkName(a.op).localeCompare(networkName(b.op)));
  const items = rates.map((rate) => {
    const name = networkName(rate.op);
    return h(
      "li",
      {},
      h("span", { text: `${name}: ${rateSummary(rate)}${rate.note ? ` (${rate.note})` : ""}` }),
      h("button", {
        type: "button",
        "aria-label": `Change your rates for ${name}`,
        text: "Change",
        onClick: () => chooseRateNetwork(rate.op),
      }),
      h("button", {
        type: "button",
        "aria-label": `Remove your rates for ${name}`,
        text: "Remove",
        onClick: () => {
          app.rates.delete(rate.op);
          if ($("rate-op").value === rate.op) fillRateForm();
          $("rate-message").textContent = `Your rates for ${name} have been removed.`;
          ratesChanged();
          $("rate-op").focus();
        },
      }),
    );
  });
  $("rate-list").replaceChildren(...items);
}

function buildRatePicker() {
  const select = $("rate-op");
  const ops = [...new Set(app.features.map((f) => f.properties.op))].sort((a, b) =>
    networkName(a).localeCompare(networkName(b)),
  );
  for (const op of ops) select.append(h("option", { value: op, text: networkName(op) }));
  select.addEventListener("change", () => {
    fillRateForm();
    $("rate-message").textContent = "";
  });
  $("rate-use").addEventListener("click", useRates);
  // Enter in one of the boxes uses the rates, rather than sending the filters form.
  $("my-rates").addEventListener("keydown", (event) => {
    if (event.key === "Enter" && event.target.tagName === "INPUT") {
      event.preventDefault();
      useRates();
    }
  });
  renderRateList();
}

// "Your own cards" (cardform.js, ADR 0035): a roaming card, app or membership with the
// networks it works on and what it charges there.
function cardsChanged() {
  renderPlansCalc();
  saveIfRemembered();
  applyFilters(); // the price labels can change
  redrawDetail();
}

function buildCardPicker() {
  const onMap = new Set(app.features.map((f) => f.properties.op));
  const networks = [...onMap].map((op) => ({ op, name: networkName(op) })).sort((a, b) => a.name.localeCompare(b.name));
  // Cards saved for a network no longer on the map keep it, so nothing is lost when a
  // feed is missing for a day.
  app.cardForm = buildCardForm({
    networks,
    known: knownCards({ plans: app.plans, withheld: app.withheld }, onMap),
    cards: app.cards,
    onChange: cardsChanged,
  });
}

// From a charger's details: open the filters at "Your own cards" for its network.
function editCards(op) {
  closeDetail();
  showFilters(true);
  $("my-cards").scrollIntoView?.({ block: "start", behavior: reducedMotion ? "auto" : "smooth" });
  app.cardForm?.edit(op);
}

// From a charger's details: open the filters at "Your own rates" for its network.
function editRate(op) {
  closeDetail();
  showFilters(true);
  $("my-rates").scrollIntoView?.({ block: "start", behavior: reducedMotion ? "auto" : "smooth" });
  chooseRateNetwork(op, app.rates.has(op) ? "rate-ac" : "rate-op");
}

function buildAttribution(layer) {
  const list = $("attribution");
  for (const statement of layer.attribution ?? []) list.append(h("li", { text: statement }));
  if (layer.licence_note) list.append(h("li", { text: layer.licence_note }));
}

// The list

function distance(a, b) {
  const dx = (a[0] - b[0]) * Math.cos(((a[1] + b[1]) / 2) * (Math.PI / 180));
  const dy = a[1] - b[1];
  return dx * dx + dy * dy;
}

// The area the map last showed. A hidden map (the list view on a small screen) has no
// size, so the list keeps using the area the visitor last looked at.
function mapArea() {
  const container = app.map?.getContainer();
  if (container && container.clientWidth > 0 && container.clientHeight > 0) {
    app.area = { bounds: app.map.getBounds(), centre: app.map.getCenter().toArray() };
  } else if (app.place) return { bounds: null, centre: app.place.centre, near: app.place.label };
  return app.map ? app.area : null;
}

function listSummary(total, shown, area) {
  const verb = total === 1 ? "matches" : "match";
  if (total === 0) return area?.bounds ? "No chargers in the map area match your filters." : "No chargers match your filters.";
  const where = area?.bounds
    ? `in the map area that ${verb} your filters, nearest the centre first`
    : `that ${verb} your filters${area ? `, nearest to ${area.near} first` : ""}`;
  const more = total > shown ? ` Showing the first ${shown}; zoom in or filter to see others.` : "";
  return `${total} charger location${total === 1 ? "" : "s"} ${where}.${more}`;
}

function renderList() {
  let candidates = app.filtered;
  const area = mapArea();
  if (area) {
    const { bounds, centre } = area;
    candidates = candidates
      .filter((f) => !bounds || bounds.contains(f.geometry.coordinates))
      .sort((a, b) => distance(a.geometry.coordinates, centre) - distance(b.geometry.coordinates, centre));
  } else {
    candidates = [...candidates].sort((a, b) => (a.properties.name ?? "").localeCompare(b.properties.name ?? ""));
  }
  const shown = candidates.slice(0, LIST_LIMIT);
  $("list-summary").textContent = listSummary(candidates.length, shown.length, area);
  const focusedKey = document.activeElement?.closest?.("#list-items")
    ? document.activeElement.dataset.key
    : null;
  const items = shown.map((feature) => {
    const p = feature.properties;
    return h(
      "li",
      {},
      h(
        "button",
        { type: "button", className: "item", "data-key": p.key, onclick: () => openDetail(p.key) },
        h(
          "span",
          { className: "name" },
          h("i", { className: `dot ${p.band}${p.down ? " out" : ""}`, "aria-hidden": "true" }),
          p.name || "Charger location",
        ),
        h("span", { className: "meta", text: `${app.operators.get(p.op) ?? p.op} · up to ${formatKw(p.kw)} · ${plugsSummary(p.plugs)}` }),
        p.lab
          ? h(
              "span",
              { className: "meta cheapest-here" },
              `Cheapest here${app.state.at !== null ? ` on ${shortWhen(app.state.at)}` : p.labtimed ? " now" : ""}: `,
              h("span", { className: `price-tag${p.labplan ? " with-plan" : ""}`, text: p.lab }),
              p.labcard ? ` with your card “${p.labcard}”` : p.labrate ? " with your own rate" : p.labplan ? " with your plan" : "",
            )
          : null,
        h("span", { className: `meta price-${p.price}`, text: p.pt || "Price unknown" }),
        p.down ? h("span", { className: "meta out-note", text: "Reported out of service at the last daily fetch" }) : null,
        p.priv || p.taxi ? h("span", { className: "meta private-note", text: privateText(p) }) : null,
      ),
    );
  });
  $("list-items").replaceChildren(...items);
  if (focusedKey) listButton(focusedKey)?.focus();
}

// Details

function listButton(key) {
  return key ? $("list-items").querySelector(`button[data-key="${CSS.escape(key)}"]`) : null;
}

// While the panel is open, what it covers cannot be reached: on a small screen that is the
// whole page behind it, on a wide screen the list it sits over. Without the map, a wide
// screen shows the panel beside the list instead, so the list stays usable.
function coverPage(open) {
  const narrow = !WIDE.matches;
  const besideList = !narrow && document.body.classList.contains("no-map");
  document.body.classList.toggle("detail-open", open);
  $("list").inert = open && !besideList;
  for (const element of [
    document.querySelector(".skip"),
    document.querySelector(".top"),
    $("filters"),
    $("notice"),
    $("map-view"),
    document.querySelector(".bottom"),
  ]) {
    element.inert = open && narrow;
  }
}

function toggleHideOut() {
  app.state = { ...app.state, working: !app.state.working };
  stateToForm();
  stateChanged();
}

// Why a location is hidden unless asked for (ADR 0023): words in its name, or every charge
// point marked for taxis only.
function privateText({ priv, taxi }) {
  return priv
    ? `Marked private or restricted: the operator's name for it includes "${priv}"`
    : "Taxis only: the operator marks every charge point here for taxis only";
}

function detailOptions() {
  const props = app.byKey.get(app.lastKey);
  const hidden = props && (props.priv || props.taxi);
  return {
    ...app.config,
    plans: app.plans,
    mine: app.mine,
    withheld: app.withheld,
    label: props ? priceLabel(props, app.state, labelPlans(app.plans, app.mine).get(props.op), ownFor(props.op)) : null,
    rate: props ? (app.rates.get(props.op) ?? null) : null,
    onEditRate: props ? () => editRate(props.op) : null,
    cards: props ? cardsFor(props.op, app.cards) : [],
    onEditCards: props ? () => editCards(props.op) : null,
    filtered: connectorFiltersOn(app.state),
    at: app.state.at,
    hideOut: app.state.working,
    onHideOut: toggleHideOut,
    privateNote: hidden
      ? `${privateText(props)}. Chargers like this are hidden unless "Show chargers marked private or restricted" is ticked in the filters.`
      : null,
  };
}

// Ticking a plan while a charger's details are open (possible on a wide screen) redraws
// them, so "You have this plan" and the cheapest line stay right. Focus stays put.
function redrawDetail() {
  if ($("detail").hidden || !app.detail) return;
  $("detail-body").replaceChildren(...renderDetail(app.detail, detailOptions()));
}

// The details' line about the price label follows the filters and ticked plans too (on a
// wide screen the filters stay usable beside the panel). Only that line is replaced, so
// focus stays where it is, for example on the "out of service" button in the panel.
function redrawDetailLabel() {
  if ($("detail").hidden || !app.detail) return;
  const { label, filtered, at } = detailOptions();
  $("detail-label")?.replaceChildren(...[mapLabelLine(app.detail, label, filtered, at)].filter(Boolean));
}

// Statuses a refresh read since the daily fetch, from a status file on this site (ADR
// 0032). The details are shown without them if the file cannot be read.
async function loadStatuses(key) {
  try {
    return liveEntry(await loadJson(liveUrl(key)), key);
  } catch {
    return null;
  }
}

async function openDetail(key, trigger) {
  const request = ++app.detailRequest;
  app.lastTrigger = trigger ?? listButton(key) ?? document.activeElement;
  app.lastKey = key;
  const panel = $("detail");
  const body = $("detail-body");
  body.replaceChildren(h("p", { role: "status", text: "Loading details…" }));
  panel.hidden = false;
  coverPage(true);
  $("close-detail").focus();
  app.detail = null;
  let content;
  let loaded = null;
  try {
    const [detail, statuses] = await Promise.all([loadJson(detailUrl(key)), loadStatuses(key)]);
    loaded = withLiveStatuses(detail, statuses);
    content = renderDetail(loaded, detailOptions());
  } catch {
    loaded = null;
    content = [h("h2", { id: "detail-heading", tabindex: "-1", text: "Details could not be loaded" })];
  }
  // A slower answer for a charger opened earlier, or for a closed panel, is dropped.
  if (request !== app.detailRequest || panel.hidden) return;
  app.detail = loaded;
  body.replaceChildren(...content);
  $("detail-heading")?.focus();
}

// Focus goes back to what opened the panel. If the list was redrawn meanwhile, it goes to
// the same charger's new button, or else to the list.
function closeDetail() {
  $("detail").hidden = true;
  coverPage(false);
  const target = document.contains(app.lastTrigger) ? app.lastTrigger : listButton(app.lastKey);
  (target ?? $("list")).focus();
}

// Views

function setView(view, { focus = false } = {}) {
  app.state.view = view;
  document.body.dataset.view = view;
  $("show-map").setAttribute("aria-pressed", String(view === "map"));
  $("show-list").setAttribute("aria-pressed", String(view === "list"));
  if (view === "map") app.map?.resize();
  showPlace();
  startPendingMap();
  if (focus && view === "list") $("list").focus();
}

// Moves the map to the place picked in the search box. A hidden map (the list view on a
// small screen) or one that has not started moves there when it is first shown; until
// then, and where there is no map at all, the list is in order of distance from the place.
function showPlace() {
  if (!app.place || !app.map || !mapVisible()) return;
  const { centre, zoom } = app.place;
  app.place = null;
  // Straight there: flying across the country would fetch background map files on the way.
  app.map.jumpTo({ center: centre, zoom });
}

function pickPlace(place) {
  app.place = place;
  showPlace();
  if (app.place) renderList();
}

// A map started inside a hidden container has no size and opens at the wrong place, so on
// a small screen that opens in the list view it starts when it is first shown: after
// pressing Map, or when the screen becomes wide enough to show both.
function mapVisible() {
  const container = $("map");
  return container.clientWidth > 0 && container.clientHeight > 0;
}

function startPendingMap() {
  if (app.mapPending && mapVisible()) {
    app.mapPending = false;
    startMap();
  }
}

// The map

// Map requests may only go to this site and the basemap host in config.json. Anything
// else (for example a source a future style adds) is sent to an address on this site that
// does not exist, so it fails here instead of reaching another host.
function requestGuard(origins) {
  const allowed = new Set([window.location.origin, ...origins]);
  return (url) => {
    try {
      if (allowed.has(new URL(url, window.location.href).origin)) return { url };
    } catch {
      // not a URL
    }
    return { url: new URL("blocked-outside-request", window.location.href).href };
  };
}

async function startMap() {
  let maplibre;
  try {
    maplibre = await import("../../vendor/maplibre-gl/maplibre-gl.mjs");
  } catch {
    return mapUnavailable(MAP_FAILED);
  }
  let styleLoaded = false;
  try {
    app.map = new maplibre.Map({
      container: "map",
      style: mapStyle(),
      bounds: [
        [-8.2, 49.9],
        [1.8, 58.7],
      ],
      maxBounds: app.config.maxBounds,
      hash: true,
      transformRequest: requestGuard(app.config.origins ?? []),
      attributionControl: {
        compact: false,
        customAttribution: "Charger data: the operators credited under Data sources and credits",
      },
      locale: {
        "Map.Title": "Map of public EV chargers. Use the list for keyboard access.",
        "GeolocateControl.FindMyLocation": "Find my location",
        "GeolocateControl.LocationNotAvailable": "Your location is not available",
      },
      fadeDuration: reducedMotion ? 0 : 300,
    });
  } catch {
    return mapUnavailable(MAP_FAILED);
  }
  app.map.addControl(new maplibre.NavigationControl({ showCompass: false }), "top-right");
  addLocateControl(maplibre);
  addGroupControl();
  showPlace();
  app.map.on("style.load", () => {
    styleLoaded = true;
    addChargerLayers();
  });
  // Errors are logged. Before the style has loaded (the basemap host is down or blocked)
  // the chargers could never be drawn, so the list takes over; later errors, such as one
  // missing tile, leave the map as it is.
  app.map.on("error", (event) => {
    console.error("Map error:", event?.error?.message ?? event);
    if (!styleLoaded || /Worker failed|WebGL/i.test(String(event?.error?.message ?? ""))) {
      mapUnavailable(styleLoaded ? MAP_FAILED : STYLE_FAILED);
    }
  });
  // Handlers named by layer stay in place when a new style (light or dark) replaces the
  // layers, so they are added once.
  // A price label or a point's letter can lie over a numbered circle's edge; the
  // charger drawn on top is opened instead of zooming in.
  app.map.on("click", "clusters", async (event) => {
    if (app.map.queryRenderedFeatures(event.point, { layers: CHARGER_TARGETS }).length) return;
    const cluster = event.features[0];
    const zoom = await app.map.getSource("chargers").getClusterExpansionZoom(cluster.properties.cluster_id);
    app.map.easeTo({ center: cluster.geometry.coordinates, zoom, duration: reducedMotion ? 0 : 500 });
  });
  // A price label opens its own charger, even where it lies over a neighbouring point
  // (but not on that point's letter, which is drawn over it): MapLibre gives the feature
  // drawn on top first.
  app.map.on("click", CHARGER_TARGETS, (event) => openDetail(event.features[0].properties.key, app.map.getCanvas()));
  for (const layers of [["clusters"], CHARGER_TARGETS]) {
    app.map.on("mouseenter", layers, () => (app.map.getCanvas().style.cursor = "pointer"));
    app.map.on("mouseleave", layers, () => (app.map.getCanvas().style.cursor = ""));
  }
  app.map.on("load", renderList);
  app.map.on("moveend", renderList);
}

function mapStyle() {
  return effectiveTheme() === "dark" ? (app.config.darkStyle ?? app.config.style) : app.config.style;
}

// Points are coloured by their fastest DC connector, or fastest AC one where there is no
// DC: circles for AC and diamonds for DC, a little larger the faster, so colour is not the
// only cue. The letter shows the price. A location whose every connector was reported out
// of service is faded. Where the browser cannot draw the diamonds, DC points are circles.
function addChargerLayers() {
  if (app.map.getSource("chargers")) return;
  app.map.addSource("chargers", {
    type: "geojson",
    data: { type: "FeatureCollection", features: app.filtered },
    cluster: app.state.group,
    ...CLUSTER,
  });
  app.grouped = app.state.group;
  const band = (values) => ["match", ["get", "band"], ...Object.entries(values).flat(), values.unknown];
  const faded = (normal) => ["case", ["get", "down"], 0.45, normal];
  const diamonds = addDiamondImages();
  const unclustered = ["!", ["has", "point_count"]];
  const isDc = ["in", ["get", "band"], ["literal", DC_BANDS]];
  app.map.addLayer({
    id: "clusters",
    type: "circle",
    source: "chargers",
    filter: ["has", "point_count"],
    paint: {
      "circle-color": "#24323f",
      "circle-radius": ["step", ["get", "point_count"], 16, 25, 20, 100, 26],
      "circle-stroke-width": 2,
      "circle-stroke-color": "#ffffff",
    },
  });
  app.map.addLayer({
    id: "points",
    type: "circle",
    source: "chargers",
    filter: diamonds ? ["all", unclustered, ["!", isDc]] : unclustered,
    paint: {
      "circle-color": band(BAND_COLOURS),
      "circle-radius": band(BAND_RADIUS),
      "circle-opacity": faded(1),
      "circle-stroke-width": 2,
      "circle-stroke-color": "#ffffff",
      "circle-stroke-opacity": faded(1),
    },
  });
  app.map.addLayer({
    id: "dc-points",
    type: "symbol",
    source: "chargers",
    filter: diamonds ? ["all", unclustered, isDc] : ["==", 1, 0],
    layout: {
      "icon-image": ["concat", "diamond-", ["get", "band"]],
      "icon-allow-overlap": true,
      "icon-ignore-placement": true,
    },
    paint: { "icon-opacity": faded(1) },
  });
  addPriceLabels(faded);
  app.map.addLayer({
    id: "cluster-count",
    type: "symbol",
    source: "chargers",
    filter: ["has", "point_count"],
    layout: { "text-field": ["get", "point_count_abbreviated"], "text-font": FONT, "text-size": 13, "text-allow-overlap": true },
    paint: { "text-color": "#ffffff" },
  });
  app.map.addLayer({
    id: "point-labels",
    type: "symbol",
    source: "chargers",
    filter: ["!", ["has", "point_count"]],
    layout: {
      "text-field": ["match", ["get", "price"], "free", "F", "priced", "£", "?"],
      "text-font": FONT,
      "text-size": 12,
      "text-allow-overlap": true,
      // The letters never push a price label off the map; they are drawn over it instead.
      "text-ignore-placement": true,
    },
    paint: { "text-color": band(BAND_LETTERS), "text-opacity": faded(1) },
  });
  renderList();
}

// A rounded box, drawn once per theme, that MapLibre stretches to fit each price label.
// Returns null where the browser cannot draw it; the labels then show without a box.
const PILL = { size: 24, radius: 7, ratio: 2 };

function pillImage(fill, edge, width) {
  const { size, radius, ratio } = PILL;
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = size * ratio;
  const context = canvas.getContext("2d");
  if (!context?.roundRect) return null;
  context.scale(ratio, ratio);
  const inset = width / 2 + 0.25;
  context.beginPath();
  context.roundRect(inset, inset, size - 2 * inset, size - 2 * inset, radius);
  context.fillStyle = fill;
  context.fill();
  context.lineWidth = width;
  context.strokeStyle = edge;
  context.stroke();
  let image;
  try {
    image = context.getImageData(0, 0, size * ratio, size * ratio);
  } catch {
    return null; // some privacy settings block reading a canvas back
  }
  // Others give back made-up pixels instead (Tor Browser, or Firefox resisting
  // fingerprinting), so the box is kept only if its corner is clear and its middle is the
  // fill colour.
  const side = size * ratio;
  const middle = (side / 2) * (side + 1) * 4;
  const rgb = [1, 3, 5].map((i) => parseInt(fill.slice(i, i + 2), 16));
  const filled = rgb.every((value, i) => Math.abs(image.data[middle + i] - value) <= 2);
  return image.data[3] === 0 && filled && image.data[middle + 3] === 255 ? image : null;
}

function addPillImages(colours) {
  const { size, radius, ratio } = PILL;
  const stretch = [[radius * ratio, (size - radius) * ratio]];
  const options = {
    pixelRatio: ratio,
    stretchX: stretch,
    stretchY: stretch,
    content: [radius * ratio, (radius / 2) * ratio, (size - radius) * ratio, (size - radius / 2) * ratio],
  };
  let added = true;
  for (const [id, fill, width] of [
    ["price-pill", colours.fill, 1.5],
    ["price-pill-plan", colours.plan, 3],
  ]) {
    if (app.map.hasImage(id)) app.map.removeImage(id);
    const image = pillImage(fill, colours.edge, width);
    if (image) app.map.addImage(id, image, options);
    else added = false;
  }
  return added;
}

// A diamond for each DC band, drawn once per style with the same white edge as the
// circles, half as wide again as the circle of that band so it looks about as large.
// Returns false where the browser cannot draw them (see pillImage).
function diamondImage(fill, radius) {
  const ratio = 2;
  const half = Math.round(radius * 1.3) + 2;
  const side = half * 2 * ratio;
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = side;
  const context = canvas.getContext("2d");
  if (!context) return null;
  context.scale(ratio, ratio);
  context.beginPath();
  const tip = half - 1.5;
  context.moveTo(half, half - tip);
  context.lineTo(half + tip, half);
  context.lineTo(half, half + tip);
  context.lineTo(half - tip, half);
  context.closePath();
  context.lineJoin = "round";
  context.fillStyle = fill;
  context.fill();
  context.lineWidth = 2;
  context.strokeStyle = "#ffffff";
  context.stroke();
  let image;
  try {
    image = context.getImageData(0, 0, side, side);
  } catch {
    return null;
  }
  const middle = (side / 2) * (side + 1) * 4;
  const rgb = [1, 3, 5].map((i) => parseInt(fill.slice(i, i + 2), 16));
  const filled = rgb.every((value, i) => Math.abs(image.data[middle + i] - value) <= 2);
  return image.data[3] === 0 && filled && image.data[middle + 3] === 255 ? image : null;
}

function addDiamondImages() {
  const images = DC_BANDS.map((id) => [`diamond-${id}`, diamondImage(BAND_COLOURS[id], BAND_RADIUS[id])]);
  if (images.some(([, image]) => !image)) return false;
  for (const [id, image] of images) {
    if (app.map.hasImage(id)) app.map.removeImage(id);
    app.map.addImage(id, image, { pixelRatio: 2 });
  }
  return true;
}

// The cheapest price the visitor can pay at each point, in a box above it (labels.js),
// at any zoom, on every point that is not grouped into a numbered circle. Where labels
// would overlap, the lowest figures are placed first (symbol-sort-key), and the others
// are left out. The layer sits under the letters in the circles, so a letter stays
// readable where a label reaches a neighbouring point; numbered circles keep labels off.
function addPriceLabels(faded) {
  const colours = PILLS[effectiveTheme()];
  const boxed = addPillImages(colours);
  app.map.addLayer({
    id: "price-labels",
    type: "symbol",
    source: "chargers",
    filter: ["all", ["!", ["has", "point_count"]], ["has", "lab"]],
    layout: {
      "text-field": ["get", "lab"],
      "text-font": FONT,
      "text-size": 12,
      "text-anchor": "bottom",
      // Clears the largest circle (13px radius and its 2px edge) with a small gap.
      "text-offset": [0, -1.45],
      "symbol-sort-key": ["get", "labk"],
      ...(boxed
        ? {
            "icon-image": ["case", ["get", "labplan"], "price-pill-plan", "price-pill"],
            "icon-text-fit": "both",
            "icon-text-fit-padding": [2, 5, 1, 5],
          }
        : {}),
    },
    paint: {
      "text-color": colours.text,
      "icon-opacity": faded(1),
      ...(boxed
        ? {}
        : {
            "text-halo-color": ["case", ["get", "labplan"], colours.plan, colours.fill],
            "text-halo-width": 2,
          }),
    },
  });
}

// The "Group" button switches grouping on and off, the same as the box in the filters.
function addGroupControl() {
  const button = h("button", {
    type: "button",
    id: "toggle-group",
    className: "group-toggle",
    "aria-pressed": String(app.state.group),
    title: "Group nearby chargers into numbered circles",
    text: "Group",
    onClick: () => {
      app.state = { ...app.state, group: !app.state.group };
      stateToForm();
      stateChanged();
    },
  });
  const container = h("div", { className: "maplibregl-ctrl maplibregl-ctrl-group" }, button);
  app.map.addControl({ onAdd: () => container, onRemove: () => container.remove() }, "top-right");
}

// "Find my location" uses MapLibre's own control, which asks the browser for one
// position and moves the map there. The position stays in the browser: only the map
// files for that area are fetched, as for any other area.
function addLocateControl(maplibre) {
  if (!("geolocation" in navigator) || !window.isSecureContext) return;
  const locate = new maplibre.GeolocateControl({
    positionOptions: { enableHighAccuracy: false, timeout: 15000, maximumAge: 60000 },
    fitBoundsOptions: { maxZoom: 12, ...(reducedMotion ? { animate: false } : {}) },
    trackUserLocation: false,
    showAccuracyCircle: true,
  });
  locate.on("error", (error) => {
    notice(
      error?.code === 1
        ? "Your browser did not allow the map to use your location. You can change this in your browser's settings."
        : "Your location could not be found just now. You can move the map by hand instead.",
    );
  });
  locate.on("geolocate", () => notice(""));
  app.map.addControl(locate, "top-right");
}

function mapUnavailable(message) {
  if (document.body.classList.contains("no-map")) return;
  try {
    app.map?.remove();
  } catch {
    // the map may not have finished starting
  }
  app.map = null;
  app.area = null;
  app.mapPending = false;
  document.body.classList.add("no-map");
  if (!$("detail").hidden) coverPage(true);
  $("show-map").disabled = true;
  notice(message);
  setView("list");
  renderList();
}

// Light and dark

function effectiveTheme() {
  return app.theme ?? (PREFERS_DARK.matches ? "dark" : "light");
}

// The page follows the device's setting (app.css) until the visitor presses the button.
function applyTheme() {
  const theme = effectiveTheme();
  document.documentElement.dataset.theme = theme;
  $("toggle-theme").setAttribute("aria-pressed", String(theme === "dark"));
  if (app.map && app.config.darkStyle) app.map.setStyle(mapStyle(), { diff: false });
}

// Settings

function setUpSettings() {
  const remember = $("remember");
  const message = $("settings-message");
  remember.checked = settings.isRemembered();
  if (!storage) {
    remember.disabled = true;
    message.textContent = "This browser does not allow saving settings.";
  }
  remember.addEventListener("change", () => {
    if (remember.checked) {
      if (settings.save(app.state, app.theme, [...app.mine], app.rates, app.cards)) {
        message.textContent = "Your settings are saved on this device: filters, map grouping, ticked charging plans, your own rates and cards, and light or dark mode if you picked one.";
      } else {
        remember.checked = false;
        message.textContent = "Your browser did not allow saving settings.";
      }
    } else {
      settings.forget();
      message.textContent = "The settings saved on this device have been deleted.";
    }
  });
  $("forget").addEventListener("click", () => {
    settings.forget();
    remember.checked = false;
    message.textContent = "The settings saved on this device have been deleted.";
  });
  // "Forget my settings" in another tab must not be undone by this one saving again.
  window.addEventListener("storage", () => {
    remember.checked = settings.isRemembered();
  });
}

// The map height depends on the header's, which wraps on narrow screens. It is measured
// into its own variable: the header's minimum height must not grow with it, or a header
// that wrapped once (a phone turned sideways and back) would never shrink again.
function trackHeaderHeight() {
  const header = document.querySelector(".top");
  const update = () => document.documentElement.style.setProperty("--header-measured", `${header.offsetHeight}px`);
  update();
  if ("ResizeObserver" in window) new ResizeObserver(update).observe(header);
}

// Start

function showFilters(open) {
  $("toggle-filters").setAttribute("aria-expanded", String(open));
  $("filters").hidden = !open;
}

function wireUp() {
  $("filters").addEventListener("change", (event) => {
    if (event.target.id === "remember") return; // handled in setUpSettings
    if (event.target.name === "plan") return; // handled in buildPlanPicker
    if (event.target.closest("#my-rates")) return; // handled in buildRatePicker
    if (event.target.closest("#my-cards")) return; // handled in cardform.js
    app.state = formToState();
    stateChanged();
  });
  $("filters").addEventListener("submit", (event) => event.preventDefault());
  setUpPlaceSearch({ load: () => loadJson("assets/places.json"), onPick: pickPlace });
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) timeMoved();
  });
  $("toggle-theme").addEventListener("click", () => {
    app.theme = effectiveTheme() === "dark" ? "light" : "dark";
    applyTheme();
    saveIfRemembered();
  });
  PREFERS_DARK.addEventListener("change", () => {
    if (!app.theme) applyTheme();
  });
  const quick = {
    "quick-rapid": (state) => ({ ...state, minkw: state.minkw >= 50 ? 0 : 50 }),
    "quick-free": (state) => ({ ...state, free: !state.free }),
    "quick-working": (state) => ({ ...state, working: !state.working }),
  };
  for (const [id, change] of Object.entries(quick)) {
    $(id).addEventListener("click", () => {
      app.state = change(app.state);
      stateToForm();
      stateChanged();
    });
  }
  $("done").addEventListener("click", () => {
    showFilters(false);
    $("toggle-filters").focus();
  });
  $("reset").addEventListener("click", () => {
    app.state = { ...defaults(), view: app.state.view, group: app.state.group };
    stateToForm();
    stateChanged();
  });
  $("toggle-filters").addEventListener("click", (event) => {
    const open = event.currentTarget.getAttribute("aria-expanded") !== "true";
    showFilters(open);
    if (open) $("filters-heading").focus?.();
  });
  $("show-map").addEventListener("click", () => {
    setView("map");
    writeAddress();
  });
  $("show-list").addEventListener("click", () => {
    setView("list", { focus: true });
    writeAddress();
  });
  // The skip link opens the list view first, so it also works on small screens where the
  // list is hidden behind the map. It leaves the address alone because the map keeps its
  // position there.
  document.querySelector(".skip").addEventListener("click", (event) => {
    event.preventDefault();
    if (!$("detail").hidden) closeDetail();
    if (!WIDE.matches && app.state.view !== "list") {
      setView("list");
      writeAddress();
    }
    $("list").focus();
  });
  $("close-detail").addEventListener("click", closeDetail);
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !$("detail").hidden) closeDetail();
  });
  WIDE.addEventListener("change", () => {
    startPendingMap();
    showPlace();
    if (!$("detail").hidden) coverPage(true);
  });
}

async function start() {
  if (hasFilterParams()) app.state = parse(window.location.search);
  else if (settings.isRemembered()) {
    app.state = settings.load() ?? defaults();
    app.savedOnly = true;
  }
  if (settings.isRemembered()) {
    app.theme = settings.theme();
    app.mine = new Set(settings.plans());
    app.rates = settings.rates();
    app.cards = settings.cards();
  }
  applyTheme();
  $("legend").open = WIDE.matches;
  trackHeaderHeight();
  wireUp();
  setUpSettings();
  setView(app.state.view);
  stateToForm();
  try {
    app.config = await loadJson("assets/config.json");
    const layer = await loadJson("data/locations.geojson");
    app.features = layer.features ?? [];
    app.schedules = layer.schedules ?? {};
    for (const { properties } of app.features) {
      properties.band = powerBand(properties.cons);
      properties.down = allOut(properties);
      app.byKey.set(properties.key, properties);
      if ((properties.cons ?? []).some((c) => c.sch)) app.timed.push({ properties, base: properties.cons });
    }
    try {
      const manifest = await loadJson("data/manifest.json");
      for (const [id, entry] of Object.entries(manifest.operators ?? {})) app.operators.set(id, entry.name);
    } catch {
      // operator names fall back to their ids
    }
    try {
      const list = await loadJson("data/plans.json");
      app.plans = list.plans ?? [];
      app.withheld = list.withheld ?? [];
    } catch {
      app.plans = []; // the map works without the plan list
      app.withheld = [];
    }
    buildNetworks();
    buildPlanPicker();
    renderPlansCalc();
    buildRatePicker();
    buildCardPicker();
    buildAttribution(layer);
  } catch {
    const failed = "The charger data could not be loaded. Please try again later.";
    $("list-summary").textContent = failed;
    notice(failed);
    return;
  }
  dropUnknownNetworks();
  stateToForm();
  writeAddress();
  applyFilters();
  if (mapVisible()) await startMap();
  else app.mapPending = true;
}

start();

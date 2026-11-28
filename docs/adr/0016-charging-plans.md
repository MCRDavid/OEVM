# 0016: Charging plans, the cheapest way to pay and the subscription calculator

Date: 2026-10-09. Status: proposed.

The owner asked for every tariff at a site to be listed, with readable names, for prices
behind a subscription to be shown with what the subscription costs, for roaming
providers such as Octopus Electroverse to be included, for visitors to pick the plans
they already have, and for a calculator showing when a paid plan pays for itself.

## Decisions

- **Two sources, chosen by the owner on 9 October 2026:** prices from operators' own open
  data feeds where they exist, plus a list copied by hand from each provider's own
  published pages for subscriptions and roaming plans. Feeds rarely say what a
  subscription costs, and roaming apps such as Electroverse show per-charger prices only
  in the app (its terms: "Electroverse sets the applicable energy and time-based rates,
  which can be found on our Electroverse app").
- **One file per provider in `providers/`,** checked by `schema/provider.py` and
  `uv run python -m pipeline.plans --validate`. Each plan records the provider's page, an
  exact quote and the date it was read, as rate limits do. Values that are not
  published are null, never estimated. Where a provider's own pages disagree, the plan
  carries a `needs_testing` note, which the map shows.
- **Provider terms come first,** as for operators. A file records what the terms say about
  reusing content (`no_restriction_found`, `attribution`, `personal_use_only`,
  `forbidden`, or `not_read` when the terms could not be read) with the clause word for word.
  Plans are listed only for the first two;
  the model refuses plans otherwise. Providers whose terms forbid reuse keep a file so
  the check is recorded. The owner chose on 9 October 2026 to ask them in writing; the
  request, its status per provider and the steps to add a provider that agrees are in
  `providers/README.md`.
- **Discounts are never turned into prices.** "25% off Electroverse's own price" is shown
  as that, because the price it comes off is not published openly. The calculator asks
  the visitor for it.
- **Plan wording comes from `pipeline/pricing.py`** (`plan_fee_text`, `plan_price_text`),
  like every other price. The only money the browser works out is the calculator's
  answer, from numbers the visitor enters or confirms; it shows its working and says it
  is a guide only.
- **"Your charging plans" stay in the browser.** Ticked plans are kept in memory, and
  saved with the other settings only after the visitor turns on "Remember my settings"
  (docs/PRIVACY_AND_COOKIES.md, rule 4). They are never sent anywhere.
- **The cheapest line compares like with like:** energy prices that include VAT, from the
  operator's tariffs and from fixed-price plans. Other charges are not compared.
- **Cheapest first (amended 10 October 2026, at the owner's request).** A site's tariffs
  are listed by price per kWh: confirmed free, then prices including VAT, then prices
  excluding VAT or with VAT not stated, then tariffs with no energy price, then unknown
  prices (`pipeline/tariffs.py`). Plans are split into "No subscription needed" and "With
  a paid subscription" (a monthly fee, or a fee not published), each listed with fixed
  prices cheapest first, then discounts largest first, then plans with no price
  (`site/assets/js/plans.js`). Operator feeds cannot say whether a tariff needs a paid
  subscription (OCPI 2.2.1 has no field for it), so the split applies to plans only.
- **Price labels on the map (amended 17 October 2026, at the owner's request).** A plan
  the visitor ticked can also give the label above a charger's point on the map, when it
  has a fixed price including VAT and no lower price is published there; on a full tie
  the operator's own price is kept (ADR 0026).
- **Plans that cannot be shown (amended 30 October 2026, at the owner's request).** An
  operator's own provider file names its networks in `own_networks`. Where its terms forbid
  reuse or allow personal use only, `data/plans.json` lists it under `withheld`, and the
  details of those networks' locations say: "Charging memberships or subscriptions from
  <operator> may be available here, but <operator>'s website terms do not allow them to be
  republished, so they are not shown. Check <operator>'s website or app for details.", with
  links to its website and terms. The note says "may", because a provider's terms are
  recorded whether or not it runs a membership. Roaming providers have no own networks, so
  the note is never shown for them, and providers whose terms have not been read get no
  note.
- **Prices for some chargers only, and VAT a page does not state (amended 1 November 2026,
  at the owner's request).** Lidl publishes one Lidl Plus price for its fast chargers and
  another for its rapid chargers, and does not say whether either includes VAT. The owner
  decided on 1 November 2026 to show them as including VAT, because the same page's other
  prices match Lidl's open data feed once 20% VAT is added (operators/lidl.yaml,
  `vat_not_stated`). A plan marked `only_at_some_chargers` shows its price in site details
  but never gives a map label or the cheapest line, because the map cannot tell which of a
  network's chargers it covers: Lidl's feed prices a rapid charger's AC socket at the rapid
  price, so the connector's current is no guide. `includes_vat` stays `null` where a
  provider says nothing, unless the owner decides otherwise, as here.

- **Saying where paying directly is cheaper (amended 15 November 2026, ADR 0034).** Where
  an operator's terms keep its prices off the map but its own pages show that paying it
  directly is cheaper than paying at the charger, its locations' details say so in this
  project's own words, without the price and quoting nothing, in place of the note that
  its memberships or subscriptions may be available.

- **The plan list folds by provider, and a calculator for every paid plan (amended 21
  November 2026, at the owner's request).** "Your charging plans" shows one fold per
  provider, with how many of its plans are ticked; a provider with a ticked plan starts
  open. Under the folds, "Is a subscription worth it for you?" offers every plan with a
  monthly fee, including those that link to no network on the map (such as be.EV's and
  Bonnet's), and the visitor types in what they pay now. In a charger's details, "What you
  pay now" starts from the lowest price the visitor has there: the lowest published price
  including VAT, a ticked plan with no monthly fee and a fixed price, or the visitor's own
  rate for that network (ADR 0035) for the currents the site has. On a tie the operator's
  own price is kept, then a ticked plan's, as on the map, and a hint says which it is. A
  plan with a fee is never the starting point, as that is what the calculator weighs up.
  The form is built in `site/assets/js/calculator.js`; the sums stay in `plans.js`.

- **A price for some chargers, where the feed tells them apart (amended 28 November 2026,
  at the owner's request).** The owner ticked both Lidl Plus plans and asked why the map
  still showed 74p at a Lidl site. The decision of 1 November above had kept such prices
  off the map. Lidl's feed has exactly two tariffs: COM309, 55p per kWh once 20% VAT is
  added, and COM311, 74p, which are the page's prices without Lidl Plus for fast and for
  rapid chargers. On 28 November 2026 every DC connector listed COM311, as did the 22 kW
  and 43 kW Type 2 sockets at sites with DC connectors (at 374 of the 417 Lidl sites on
  the map), while COM309 was listed only by AC Type 2 sockets of 7.36 kW and 22 kW. So:
  - A provider file may name, for a plan marked `only_at_some_chargers` with a fixed
    price, the exact OCPI ids of its chargers' tariffs in the networks' own feeds
    (`charger_tariffs`: the ids, the basis and the date checked). Tariffs are never
    matched by name.
  - Such a plan gets a price in `data/plans.json`, and the map file names it on each
    connector that lists one of those tariffs (`cons[].plans`, left out where there is
    none). When ticked, its price counts for a label and the cheapest line only at those
    connectors, like any other price there, and the label and line say "with your plan".
    A site's details list it, and offer it in the calculator, only where a connector
    lists one of its tariffs. A plan for some chargers that names no tariffs stays as
    before: shown in details, never compared (Polestar Charge's DC discounts).
  - Lidl Plus fast names COM309 and Lidl Plus rapid COM311. A Type 2 socket on a rapid
    machine therefore gets the rapid Lidl Plus price (59p), not the fast one (40p): the
    page gives the rapid price for paying on the rapid charging machines, and the feed
    prices those sockets with the rapid tariff. That reading is inferred from the feed.
  - If the feed's tariff ids change, the plan simply stops matching and its price leaves
    the map until the provider file is updated; it is never applied by guesswork.

## Needs testing

- The figures where a provider's own pages disagree (marked in the provider files).
- Which networks each roaming plan covers, where the provider's page does not say.
- Whether Lidl Plus charges its rapid price at the Type 2 socket of a rapid machine, as
  the feed's tariffs suggest (amendment of 28 November 2026).
